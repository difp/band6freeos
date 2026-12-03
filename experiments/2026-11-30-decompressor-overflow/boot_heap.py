#!/usr/bin/env python3
"""Boot the patched payload, then run the SysInit task, and snapshot the heap.

Phase 1 runs the real startup to `svc 0` at `0xdee62` (just before the
scheduler hands control to the first task).  FreeRTOS's SVC handler is not
emulated; instead phase 2 restores the saved context of the `SysInit` task
(TCB at `0x20009538`, entry `0x588`) and runs it directly.  That task does the
BLE/app initialisation, which is where the runtime `malloc`s happen.

Unicorn cannot decode `mrs`/`msr` for the system registers, so the image is
patched first (`boot_patch.py`); peripheral status reads are satisfied with
pre-filled pages and two tiny hooks.  Nothing here touches the band.

Usage:
    python3 boot_heap.py payload_patched.bin
"""

from __future__ import annotations

import struct
import sys

from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_HOOK_MEM_READ_UNMAPPED,
    UC_HOOK_MEM_WRITE_UNMAPPED,
    UC_MODE_THUMB,
    Uc,
    UcError,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_R12,
    UC_ARM_REG_SP,
)

FLASH_SIZE = 0x0024_0000
SRAM_BASE = 0x2000_0000
SRAM_SIZE = 0x0008_0000
CTRL = 0x2000_401C
MALLOC = 0x0DF14C
FREE = 0x0DF258
SVC = 0x0DEE62
PX_CURRENT_TCB = 0x2000_3EB8
SYSINIT_TCB = 0x2000_9538
SYSINIT_ENTRY = 0x0000_0588

# RTOS helpers that only block or yield.  In a single-task emulation they
# would spin forever, and they do not allocate, so they are stubbed out.
SKIP = {
    0x0DE098: 0,
    0x0DDF3C: 0,
    0x0DDF50: 0,
    0x030BD4: 0,
    0x030C5C: 0,
}

WINDOWS = [
    (0x1000_0000, 0x0010_0000),
    (0x3000_0000, 0x0010_0000),
    (0x3400_0000, 0x0010_0000),
    (0x3600_0000, 0x0200_0000),
    (0x3800_0000, 0x0010_0000),
    (0x4000_0000, 0x0100_0000),
    (0x5000_0000, 0x0100_0000),
    (0xE000_0000, 0x0010_0000),
]

R4_R11 = (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
          UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11)


def u32(uc, address: int) -> int:
    return struct.unpack("<I", uc.mem_read(address, 4))[0]


def dump_heap(uc) -> None:
    head = u32(uc, CTRL)
    print(f"heap ctrl: head=0x{head:08x} max=0x{u32(uc, CTRL + 0x10):x}")
    p, n = head, 0
    while p and n < 24:
        nxt, size = u32(uc, p), u32(uc, p + 4)
        print(f"  chunk 0x{p:08x}: next=0x{nxt:08x} size=0x{size:x}")
        p = nxt
        n += 1
    if p:
        print(f"  ... (more than {n} chunks)")


def restore_context(uc, tcb: int) -> int:
    """Apply the FreeRTOS SVC-handler context restore for ``tcb``."""
    psp = u32(uc, tcb)
    for i, reg in enumerate(R4_R11):
        uc.reg_write(reg, u32(uc, psp + 4 * i))
    frame = psp + 0x24
    regs = [u32(uc, frame + 4 * i) for i in range(8)]
    for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                           UC_ARM_REG_R3), regs[:4]):
        uc.reg_write(reg, value)
    uc.reg_write(UC_ARM_REG_R12, regs[4])
    uc.reg_write(UC_ARM_REG_LR, regs[5])
    uc.reg_write(UC_ARM_REG_PC, regs[6])
    uc.reg_write(UC_ARM_REG_SP, frame + 0x20)
    return regs[6]


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else "payload_patched.bin"
    image = open(path, "rb").read()

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0, FLASH_SIZE)
    uc.mem_write(0, image)
    uc.mem_map(SRAM_BASE, SRAM_SIZE)
    for base, size in WINDOWS:
        uc.mem_map(base, size)
    uc.mem_write(0x5000_0000, b"\xff" * 0x1000)
    uc.mem_write(0x5001_0000, b"\xff" * 0x1000)
    uc.mem_write(0x4000_0000, b"\xff" * 0x1000)
    uc.mem_write(0x1000_0000, b"\xff" * 0x1000)
    uc.mem_write(0x3007_0000, b"\xff" * 0x1000)

    sp = struct.unpack_from("<I", image, 0)[0]
    reset = struct.unpack_from("<I", image, 4)[0]
    uc.reg_write(UC_ARM_REG_SP, sp)

    allocs: list[tuple[int, int]] = []      # (size, returned pointer)
    frees: list[tuple[int, int]] = []       # (pointer, 0)
    pending: list[tuple[str, int, int]] = []
    entries = [0, 0]
    phase = ["boot"]
    stop_reason: list[str] = []
    ring: list[int] = []
    instr = [0]
    sample = [0]
    traced = [False]
    hang_traced = [False]
    task_creates: list[tuple[int, int, int]] = []

    def backtrace(uc, label):
        sp = uc.reg_read(UC_ARM_REG_SP)
        lr = uc.reg_read(UC_ARM_REG_LR)
        print(f"  [{label}] sp=0x{sp:08x} lr=0x{lr:08x}")
        for i in range(0, 0x60, 4):
            w = u32(uc, sp + i)
            if 0 < w < FLASH_SIZE or 0x20000300 <= w < 0x20008970:
                print(f"    [sp+0x{i:02x}] 0x{w:08x}")

    def on_code(uc, address, _size, _user):
        if address in SKIP:
            uc.reg_write(UC_ARM_REG_R0, SKIP[address])
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            return
        instr[0] += 1
        if instr[0] - sample[0] >= 5_000_000:
            sample[0] = instr[0]
            print(f"  [{instr[0]//1_000_000}M] pc=0x{address:08x} "
                  f"ctrl=0x{u32(uc, CTRL):08x} heap_max=0x{u32(uc, CTRL + 0x10):x}")
        ring.append(address)
        if len(ring) > 64:
            del ring[0]
        if pending and address == (pending[0][2] & ~1):
            kind, arg, _ret = pending.pop(0)
            if kind == "malloc":
                allocs.append((arg, uc.reg_read(UC_ARM_REG_R0)))
            else:
                frees.append((arg, 0))
                print(f"  free(0x{arg:08x})")
        if address == MALLOC:
            entries[0] += 1
            pending.append(("malloc", uc.reg_read(UC_ARM_REG_R0),
                            uc.reg_read(UC_ARM_REG_LR)))
        elif address == FREE:
            entries[1] += 1
            pending.append(("free", uc.reg_read(UC_ARM_REG_R0),
                            uc.reg_read(UC_ARM_REG_LR)))
        elif address == 0xDAA4A:
            uc.mem_write(0x2005D40F, b"\x01")
        elif address == 0xD27D2:
            uc.mem_write(0x50030900, bytes(4))
        elif address == 0x20002F78:
            # Self-clearing "busy" bit in the QSPI/cache register block.
            uc.mem_write(0x50000704, bytes(4))
        elif address == 0xD4D9A:
            # QSPI controller command-complete bit at 0x50020800 never
            # self-clears in emulation; force it so the poll exits.
            cur = u32(uc, 0x5002_0800)
            uc.mem_write(0x5002_0800, struct.pack("<I", cur | 0x4000))
        elif address == 0x1AB34:
            # ADC/PMU conversion start bit at 0x50020800; no real hardware,
            # so report the conversion already finished (bit1 == 0).
            cur = u32(uc, 0x5002_0800)
            uc.mem_write(0x5002_0800, struct.pack("<I", cur & ~2))
        elif address == 0x1AB40:
            # ADC result register: report ~3.0 V (raw 0xa000) so the battery
            # check in SysInit passes.
            uc.mem_write(0x5002_0818, struct.pack("<I", 0xA000))
        elif address == 0x20000694:
            # Charger/fuel-gauge status register: report "ready, data valid"
            # (bit0 clear, bit1 set) so the bit-banged poll exits.
            uc.reg_write(UC_ARM_REG_R0, 2)
        elif address == 0x20000C98 and not traced[0]:
            traced[0] = True
            backtrace(uc, "flash/otp driver loop")
        elif address == 0x20000C9E:
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif address == 0x200011E6:
            # Same QSPI/flash wait-for-ready loop.
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif address == 0xDEE40 and not hang_traced[0]:
            hang_traced[0] = True
            backtrace(uc, "task-exit hang")
            uc.emu_stop()
        elif address == 0xDDB60:
            # xTaskCreate(entry, name, stackDepthWords, param, prio, handle)
            task_creates.append((uc.reg_read(UC_ARM_REG_R0),
                                 uc.reg_read(UC_ARM_REG_R2),
                                 uc.reg_read(UC_ARM_REG_R1)))
        elif address == 0xDC7A8 and phase[0] == "task":
            # Calibration lookup found no OTP table; supply a dummy value so
            # the configASSERT does not stop the init.
            sp = uc.reg_read(UC_ARM_REG_SP)
            if u32(uc, sp + 4) == 0:
                uc.mem_write(sp + 4, struct.pack("<I", 0x1234))
        elif address == SVC:
            if phase[0] == "boot":
                phase[0] = "task"
                stop_reason.append("svc")
                uc.emu_stop()
            else:
                stop_reason.append("svc-in-task")
                uc.emu_stop()
        elif address == 0xDE40 and phase[0] == "task":
            stop_reason.append("panic-loop")
            uc.emu_stop()

    def on_read(uc, _access, address, size, _value, _user):
        print(f"  READ unmapped 0x{address:08x} size {size} "
              f"pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}")
        return False

    def on_write(uc, _access, address, size, value, _user):
        print(f"  WRITE unmapped 0x{address:08x} size {size} value 0x{value:x} "
              f"pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}")
        return False

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED, on_read)
    uc.hook_add(UC_HOOK_MEM_WRITE_UNMAPPED, on_write)

    def call1(fn: int, arg: int) -> int:
        ret = 0x0FF0_0000
        uc.reg_write(UC_ARM_REG_R0, arg)
        uc.reg_write(UC_ARM_REG_LR, ret | 1)
        uc.emu_start(fn | 1, ret, count=2_000_000)
        return uc.reg_read(UC_ARM_REG_R0)

    error = None
    try:
        uc.emu_start(reset, 0, count=80_000_000)
    except UcError as exc:  # noqa: BLE001
        error = exc
    print(f"boot stop: pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}"
          + (f" ({error})" if error else ""))
    print(f"boot malloc/free: {len(allocs)}/{entries[0]} "
          f"{len(frees)}/{entries[1]}")

    if phase[0] == "task" and not error:
        uc.mem_write(PX_CURRENT_TCB, struct.pack("<I", SYSINIT_TCB))
        entry = restore_context(uc, SYSINIT_TCB)
        print(f"starting SysInit: entry=0x{entry:08x} "
              f"sp=0x{uc.reg_read(UC_ARM_REG_SP):08x}")
        error = None
        try:
            uc.emu_start(entry | 1, 0, count=60_000_000)
        except UcError as exc:  # noqa: BLE001
            error = exc
        print(f"task stop: pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}"
              f" reason={stop_reason[-1] if stop_reason else '-'}"
              + (f" ({error})" if error else ""))
        print("last PCs:", " ".join(f"0x{a:08x}" for a in ring[-24:]))
        dump_heap(uc)

        # Run the remaining pre-created tasks with the same hardware stubs.
        # They are event-driven and will block, but any allocation they make
        # before blocking belongs to the boot steady state.
        for tcb in (0x2000_9738, 0x2000_9DE8):
            uc.mem_write(PX_CURRENT_TCB, struct.pack("<I", tcb))
            entry = restore_context(uc, tcb)
            before = u32(uc, CTRL)
            print(f"starting task tcb=0x{tcb:08x} entry=0x{entry:08x} "
                  f"sp=0x{uc.reg_read(UC_ARM_REG_SP):08x}")
            error = None
            try:
                uc.emu_start(entry | 1, 0, count=8_000_000)
            except UcError as exc:  # noqa: BLE001
                error = exc
            print(f"  stop pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}"
                  + (f" ({error})" if error else "")
                  + f" head 0x{before:08x} -> 0x{u32(uc, CTRL):08x}")
            print("  last PCs:", " ".join(f"0x{a:08x}" for a in ring[-12:]))
        dump_heap(uc)

        # `vTaskDelete(NULL)` defers the current task's cleanup to the idle
        # task, which frees pxStack and then the TCB.  SysInit's TCB is the
        # second boot allocation and its stack is the first.
        call1(FREE, 0x2000_8978)
        call1(FREE, 0x2000_9538)
        print("after idle-task cleanup of SysInit:")
        dump_heap(uc)
        for name, addr in (("queue_global@2005bc28", 0x2005_BC28),
                           ("dfu_singleton@2005bc20", 0x2005_BC20),
                           ("timer@2005bc30", 0x2005_BC30),
                           ("worker_q@2000400c", 0x2000_400C),
                           ("res_handle@2007ad60", 0x2007_AD60),
                           ("res_vtable@2007ad64", 0x2007_AD64),
                           ("slot_handle@2005bc80", 0x2005_BC80),
                           ("slot_size@2005bc84", 0x2005_BC84),
                           ("handle2@2005bc88", 0x2005_BC88),
                           ("total_out@2005bc8c", 0x2005_BC8C),
                           ("done@2005bc90", 0x2005_BC90),
                           ("done2@2005bc94", 0x2005_BC94)):
            print(f"  {name} = 0x{u32(uc, addr):08x}")
        print(f"  worker TCB 0x20010498: pxTopOfStack=0x{u32(uc, 0x20010498):08x} "
              f"pxStack=0x{u32(uc, 0x20010498 + 0x30):08x}")
        print("NVMS handle list @0x20007a94:")
        obj = u32(uc, 0x2000_7A94)
        seen = 0
        while obj and seen < 32:
            print(f"  obj=0x{obj:08x} id={uc.mem_read(obj + 0xD, 1)[0]} "
                  f"next=0x{u32(uc, obj):08x} vtable=0x{u32(uc, obj + 4):08x} "
                  f"f8=0x{u32(uc, obj + 8):08x} "
                  f"f10=0x{u32(uc, obj + 0x10):08x} "
                  f"f12=0x{u32(uc, obj + 0x12):08x}")
            obj = u32(uc, obj)
            seen += 1

        if len(argv) > 2:
            data = bytes(uc.mem_read(SRAM_BASE, SRAM_SIZE))
            open(argv[2], "wb").write(data)
            print(f"snapshot written: {argv[2]} ({len(data)} bytes)")
            return 0

        # Now the live DFU sequence.  D2 allocates the 0x48 session object,
        # then the two 0x2000 session buffers, then (once) a 0x2c timer.
        # D5 allocates/frees a 0x1000 CRC buffer, and D6's decompressor
        # allocates 0x1400 + 0x1000 + 4.
        session = call1(MALLOC, 0x48)
        sess = [call1(MALLOC, 0x2000), call1(MALLOC, 0x2000)]
        timer = call1(MALLOC, 0x2C)
        crc = call1(MALLOC, 0x1000)
        print(f"D2 session=0x{session:08x} buffers={[hex(x) for x in sess]} "
              f"timer=0x{timer:08x}")
        print(f"D5 crc buffer: 0x{crc:08x}")
        call1(FREE, crc)
        dump_heap(uc)
        buf = call1(MALLOC, 0x1400)
        out = call1(MALLOC, 0x1000)
        state = call1(MALLOC, 4)
        print(f"D6 decompressor: buf=0x{buf:08x} out=0x{out:08x} "
              f"state=0x{state:08x}")
        t = 0x2007_FE84
        print(f"delta = 0x{buf - 0x20008970:x}  "
              f"total = 0x{t - buf:x}  window 0x17c")
        dump_heap(uc)

    print(f"total malloc/free: {len(allocs)}/{entries[0]} "
          f"{len(frees)}/{entries[1]}")
    for size, ptr in allocs:
        print(f"  malloc 0x{size:6x} -> 0x{ptr:08x}")
    print("xTaskCreate calls:")
    for entry, depth, name in task_creates:
        print(f"  entry=0x{entry:08x} stack={depth * 4:#x} name=0x{name:08x}")
    dump_heap(uc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

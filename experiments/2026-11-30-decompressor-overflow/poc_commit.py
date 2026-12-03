#!/usr/bin/env python3
"""Execute `commit.bin` with a mock NVMS layer and verify the product header.

The mock models what survives the overflow: the NVMS objects allocated at boot
sit below the decompressor buffer, so they are intact.  Reads, the slot
pointer, and the erase/write helper are served from a bytearray flash.

Success means both `Pp` copies now name the inactive slot and their CRC16 is
valid, i.e. the next boot has an upgrade image.

Usage:
    python3 poc_commit.py commit.bin [payload.bin]
"""

from __future__ import annotations

import struct
import sys

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

sys.path.insert(0, "../2026-11-29-offline-emulation")
sys.path.insert(0, "../../tools/src")
from probe import Machine, SRAM_TOP  # noqa: E402
from miband6lab.da1469x import build_product_header  # noqa: E402

FLASH_SIZE = 0x700000
NVMS_BASE = 0x2000_7800
LIST_HEAD = 0x2000_7A94
SCRATCH = 0x2000_4000
SHELL_LOAD = 0x2000_5000
RESET_REG = 0xE000_ED0C
PARTS = {0x13: 0x0, 0x11: 0x2000, 0x12: 0x400000}
STARTS = {0x13: 0, 0x11: 0x2000, 0x12: 0x400000}
SECTORS = {0x13: 2, 0x11: 0x2FE, 0x12: 0x2FE}


class MockNvms:
    def __init__(self, flash: bytearray, fail_read=None) -> None:
        self.flash = flash
        self.dev = {pid: NVMS_BASE + i * 0x20
                    for i, pid in enumerate(PARTS)}
        self.part = {addr: PARTS[pid] for pid, addr in self.dev.items()}
        self.reset = False
        self.writes: list[tuple[int, int, int]] = []
        self.fail_read = fail_read      # (dev, off) -> return 0

    def install(self, uc) -> None:
        ids = list(PARTS)
        for i, pid in enumerate(ids):
            addr = self.dev[pid]
            nxt = self.dev[ids[i + 1]] if i + 1 < len(ids) else 0
            uc.mem_write(addr, struct.pack("<II", nxt, NVMS_BASE + 0x100))
            uc.mem_write(addr + 0xC,
                         bytes([0xEA, pid, 0xFF, 0])
                         + struct.pack("<HH", STARTS[pid] // 0x1000,
                                       SECTORS[pid]))
        uc.mem_write(LIST_HEAD, struct.pack("<I", self.dev[0x13]))

    def base(self, dev: int) -> int | None:
        return self.part.get(dev)

    def read(self, dev: int, off: int, buf: int, length: int, uc) -> int:
        base = self.base(dev)
        if base is None or (self.fail_read and (dev, off) == self.fail_read):
            return 0
        data = bytes(self.flash[base + off:base + off + length])
        uc.mem_write(buf, data + bytes(length - len(data)))
        return length

    def pointer(self, dev: int, off: int, buf: int, uc) -> bool:
        base = self.base(dev)
        if base is None:
            return False
        uc.mem_write(buf, struct.pack("<I", 0x3600_0000 + base + off))
        return True

    def write(self, dev: int, off: int, buf: int, length: int, uc) -> bool:
        base = self.base(dev)
        if base is None or off + length > 0x1000 * 0x100000:
            return False
        data = bytes(uc.mem_read(buf, length))
        self.flash[base + off:base + off + length] = data
        self.writes.append((dev, off, length))
        return True


def main(argv: list[str]) -> int:
    shell_path = argv[1] if len(argv) > 1 else "commit.bin"
    payload_path = argv[2] if len(argv) > 2 else "/tmp/opencode/payload.bin"
    fail_read = "--fail-read" in argv   # fail the first copy read
    argv = [a for a in argv if a != "--fail-read"]
    shell = open(shell_path, "rb").read()
    payload = open(payload_path, "rb").read()

    flash = bytearray(b"\xff" * FLASH_SIZE)
    pp = build_product_header(0x2000, flash="W25Q256JW")
    flash[0:0x1000] = pp
    flash[0x1000:0x2000] = pp
    # make the inactive slot look like it holds an image
    flash[0x400000:0x400004] = b"Qq\x10\x00"

    m = Machine(payload)
    uc = m.uc
    uc.mem_map(RESET_REG & ~0xFFF, 0x1000)
    uc.mem_write(SHELL_LOAD, shell)
    mock = MockNvms(flash)
    if fail_read:
        mock.fail_read = (mock.dev[0x12], 0x78000)
    mock.install(uc)

    def hook(uc, address, _size, _user):
        if address in (0xDE098, 0xDF258, 0xDDF50, 0x30BD4, 0x30C5C):
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address == 0xE7ABC:
            rc = mock.read(uc.reg_read(UC_ARM_REG_R0),
                           uc.reg_read(UC_ARM_REG_R1),
                           uc.reg_read(UC_ARM_REG_R2),
                           uc.reg_read(UC_ARM_REG_R3), uc)
            uc.reg_write(UC_ARM_REG_R0, rc)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address == 0xE7B02:
            mock.pointer(uc.reg_read(UC_ARM_REG_R0),
                         uc.reg_read(UC_ARM_REG_R1),
                         uc.reg_read(UC_ARM_REG_R3), uc)
            uc.reg_write(UC_ARM_REG_R0, uc.reg_read(UC_ARM_REG_R2))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address == 0x52628:
            mock.write(uc.reg_read(UC_ARM_REG_R0),
                       uc.reg_read(UC_ARM_REG_R1),
                       uc.reg_read(UC_ARM_REG_R2),
                       uc.reg_read(UC_ARM_REG_R3), uc)
            uc.reg_write(UC_ARM_REG_R0, 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def on_write(uc, access, address, size, value, _user):
        if address == RESET_REG:
            mock.reset = True
            uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.hook_add(UC_HOOK_MEM_WRITE, on_write)

    sp = SRAM_TOP - 0x100
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, 0x0FF0_0001)
    error = None
    try:
        uc.emu_start(SHELL_LOAD | 1, 0, count=2_000_000)
    except Exception as exc:  # noqa: BLE001
        error = exc

    want = build_product_header(0x2000, 0x400000, flash="W25Q256JW")
    a = bytes(flash[0:0x1000])
    b = bytes(flash[0x1000:0x2000])
    update = struct.unpack_from("<I", flash, 6)[0]
    if fail_read:
        slot_marker = bytes(flash[0x400000:0x400004])
        untouched = bytes(flash[0:0x1000]) == build_product_header(
            0x2000, flash="W25Q256JW") and slot_marker == b"Qq\x10\x00"
        print(f"writes: {[(hex(d), hex(o), hex(n)) for d, o, n in mock.writes]}")
        print(f"reset requested: {mock.reset}, pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}"
              + (f" ({error})" if error else ""))
        print(f"fail-safe: pp untouched={untouched}, "
              f"slot writes={len(mock.writes)}")
        ok = mock.reset and untouched and not mock.writes
        print("fail-safe:", "PASS" if ok else "FAIL")
        return 0 if ok else 1

    print(f"writes: {[(hex(d), hex(o), hex(n)) for d, o, n in mock.writes]}")
    print(f"reset requested: {mock.reset}, pc=0x{uc.reg_read(UC_ARM_REG_PC):08x}"
          + (f" ({error})" if error else ""))
    print(f"Pp+6 at 0    = 0x{update:x}")
    print(f"Pp[0] == built header: {a == want}")
    print(f"Pp[1] == built header: {b == want}")
    ok = mock.reset and a == want and b == want
    print("commit:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3
"""Full offline boot path: Pp -> stage-1 plan -> CMAC copy -> trampoline -> OS.

Builds the minimal C OS from this directory, links it at 0x16022400, wraps
it in Qq, runs the real C stage-1 plan on a 32 MiB flash model, then
executes the real `stage1_jump.S` under Unicorn with the produced handoff
and CMAC copy.  The OS boots the factory CMAC image through the real
`cmac_boot()` and only then resets the A/B counter through
`stage1_os_mark_healthy`.  The CMAC registers and the CMI handshake are
modelled in Unicorn; no hardware is involved.

The calibration records come from a synthetic image of NVMS partition 2
("ble_platform", flash 0x1FF000), using the flat record map recovered from
the firmware table at payload 0x217b94 (see experiments/2026-12-03-nvms).
Each record is `len` raw bytes at a fixed offset, the last byte being the
stock commit flag.  Scenarios:

  * healthy CMAC: records found; counter B gets seq=2 count=0, marker set;
  * stuck CMI: `cmac_boot` times out, no healthy marker, counter kept;
  * record 0x07 uncommitted: 0x32 fallback, boot still healthy;
  * erased partition: 0x32 fallback and image defaults kept;
  * record 0x11 erased: queue words published, flag/notify not touched.

Usage: test_full_boot.py [arm-toolchain-bin] [cc]
SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import os
import pathlib
import struct
import subprocess
import sys
import zlib

from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ,
                     UC_MODE_THUMB, Uc, UcError)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_MSP,
                               UC_ARM_REG_PC, UC_ARM_REG_PRIMASK,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R6, UC_ARM_REG_R7,
                               UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M33)

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[1]
STAGE1 = ROOT / "experiments/2026-11-30-decompressor-overflow"
CMAC = ROOT / "experiments/2026-11-28-cmac"
TOOL = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                    "/home/ordin/zephyr-sdk-0.17.0/arm-zephyr-eabi/bin")
CC = sys.argv[2] if len(sys.argv) > 2 else "cc"
WORK = pathlib.Path("/tmp/opencode/stage1-full-boot")

SRAM_BASE, SRAM_SIZE = 0x20000000, 0x00080000
ALIAS_BASE, ALIAS_SIZE = 0x16000000, 0x00400000
QSPI_ALIAS, QSPI_SIZE = 0x36000000, 0x00400000
PERIPH = 0x50000000
CODE = 0x20000100
TRAP = 0x0FF00000
HANDOFF_ADDR = 0x2007F100
RESULT = 0x2007F200
MARKER_OK = 0x600DC0DE
MARKER_FAIL = 0xDEADBEEF
HANDOFF_MAGIC = 0x48314253

# SRAM upload rehearsal: the OS image is linked at and started from here.
RAM_IMAGE = 0x20063800
RAM_IMAGE_SIZE = 0x00003800
BUF = 0x2005B84C                 # overflow span / fake gate home
CH = 0x2005BAF4
STOCK_DATA = 0x2007B000          # upload shell request buffer
STOCK_STACK = 0x2007D000
MEMCPY_STUB = 0x1496D2
BUILDER_STUB = 0x516E0
GATE_STUB = 0x132A4

CMAC_CODE_BASE = 0x20035400
CMAC_IMG_PARAM = 0x2004A5BC
CMAC_SEED_ADDR = 0x200503F8
CMAC_SEED = 0xDEADBEEF
CMAC_SHARED = 0x20050400
CMAC_S2C = 0x2004FFE8
CMAC_C2S = 0x200501E8
CMI_MAGIC = 0xA55A
LIVE_DUMP = (HERE.parent / "2026-12-03-nvms" /
             "ble_platform-2026-12-03.bin")
# NVMS partition 2 ("ble_platform") on the real band has not been dumped
# yet.  Offsets/lengths are the stock map at payload 0x217b94, entry at
# 0x217bdc: {u8 id, u8 flags, u16 len, u32 offset}.  The length includes the
# trailing flag byte that 0xdf3fc checks.
NVMS_BASE = 0x001FF000
NVMS_SIZE = 0x00001000
CAL_MAP = {
    0x07: (0x07, 3),
    0x40: (0x17, 3),
    0x41: (0x1A, 2),
    0x42: (0x1C, 2),
    0x43: (0x1E, 3),
    0x44: (0x21, 3),
    0x11: (0x13, 2),
}
CAL_RECORDS = {
    0x07: b"\x34\x12\x00",
    0x40: b"\x78\x56\x00",
    0x41: b"\x9a\x00",
    0x42: b"\xbc\x00",
    0x43: b"\xf0\xde\x00",
    0x44: b"\x22\x11\x00",
    0x11: b"\x01\x00",
}

REG_CLK_RADIO = 0x50000010
REG_CMI_CODE_BASE = 0x50050020
REG_CMI_DATA_BASE = 0x50050024
REG_CMI_SHARED_BASE = 0x50050028
REG_CMI_END = 0x5005002C
REG_BUSY_RESET = 0x50050078

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, cwd=HERE)


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else \
                (crc << 1) & 0xFFFF
    return crc


def counter_record(sequence: int, count: int) -> bytes:
    body = b"BC01" + struct.pack("<II", sequence, count)
    return body + struct.pack("<H", crc16(body))


def build_os(ram_boot: bool = False,
             link_ram: bool = False,
             h4: bool = False) -> pathlib.Path:
    tag = "-ramrun" if link_ram else ("-ram" if ram_boot else "")
    if h4:
        tag += "-h4"
    elf = WORK / f"os_skeleton{tag}.elf"
    raw = WORK / f"os_skeleton{tag}.bin"
    extra = ["-DOS_MODEL"]
    if ram_boot or link_ram:
        extra.append("-DOS_RAM_BOOT")
    if link_ram:
        extra.append("-DOS_RAM_LINK")
    if h4:
        extra += ["-DOS_DIAG_CMI", "-DOS_DIAG_H4", "-DBLE_HCI_TX_H4"]
    linker = "os_skeleton_ram.ld" if link_ram else "os_skeleton.ld"
    size_flags = (["-ffunction-sections", "-fdata-sections",
                   "-Wl,--gc-sections"] if link_ram else [])
    opt = "-Os" if (h4 or link_ram) else "-O2"
    # No IT blocks: Unicorn 2.1.4 mis-tracks ITSTATE after a 4-instruction
    # IT block and then rejects the following conditional B.W as invalid.
    # The live builder uses the same flags so rehearsal == flown image.
    run([str(TOOL / "arm-zephyr-eabi-gcc"), "-mcpu=cortex-m33", "-mthumb",
         "-nostdlib", "-ffreestanding", "-fno-builtin",
         "-fno-stack-protector", "-fno-if-conversion", "-fno-if-conversion2",
         opt, *size_flags, "-I", str(STAGE1),
         "-I", str(CMAC), "-I", str(HERE), "-Wl,--build-id=none",
         "-T", str(HERE / linker), "-o", str(elf),
         "-I", str(HERE.parent / "2026-12-03-nvms"), *extra,
         str(HERE / "os_startup.S"), str(HERE / "os_skeleton.c"),
         str(HERE / "os_libc.c"), str(HERE / "ble_hci.c"),
         str(HERE / "ble_gatts.c"),
         str(HERE / "ble_dfu.c"),
         str(CMAC / "cmac_cmi.c"),
         str(STAGE1 / "qspi_stage1.c"),
         str(STAGE1 / "qspi_stage1_boot.c"), str(CMAC / "cmac_boot.c"),
         str(CMAC / "cmac_pdc.c"),
         str(HERE.parent / "2026-12-03-nvms" / "nvms_record.c")])
    run([str(TOOL / "arm-zephyr-eabi-objcopy"), "-O", "binary", str(elf),
         str(raw)])
    payload = raw.read_bytes()
    sp, reset = struct.unpack_from("<II", payload, 0)
    if sp != 0x2007E000 or reset & 1 == 0:
        raise SystemExit(f"bad OS vectors: sp={sp:#x} reset={reset:#x}")
    if link_ram:
        if not RAM_IMAGE <= (reset & ~1) < RAM_IMAGE + RAM_IMAGE_SIZE:
            raise SystemExit(f"RAM OS reset outside image: {reset:#x}")
        if len(payload) > RAM_IMAGE_SIZE:
            raise SystemExit(f"RAM OS image too large: {len(payload)}")
    header = b"Qq" + struct.pack("<II", len(payload),
                                  zlib.crc32(payload) & 0xFFFFFFFF)
    header += b"\x00" * (0x400 - len(header))
    fw = WORK / f"os_skeleton{tag}.fw"
    fw.write_bytes(header + payload)
    print(f"OS image: {len(payload)} bytes, sp={sp:#x} reset={reset:#x}")
    return fw


def build_plan(os_fw: pathlib.Path) -> tuple[bytes, bytes]:
    tool = WORK / "plan_tool"
    run([CC, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
         "-I", str(STAGE1), str(HERE / "plan_tool.c"),
         str(STAGE1 / "qspi_stage1.c"), str(STAGE1 / "qspi_stage1_boot.c"),
         "-o", str(tool)])
    handoff = WORK / "handoff.bin"
    cmac = WORK / "cmac.bin"
    print(subprocess.run([str(tool), str(os_fw), str(handoff), str(cmac)],
                         check=True, capture_output=True, text=True).stdout,
          end="")
    return handoff.read_bytes(), cmac.read_bytes()


def nvms_image(records) -> bytes:
    """Build a flat NVMS partition image from the recovered record map."""
    image = bytearray(b"\xFF" * NVMS_SIZE)
    for record_id, raw in records.items():
        off, length = CAL_MAP[record_id]
        if len(raw) != length:
            raise SystemExit(f"record {record_id:#x}: bad length {len(raw)}")
        image[off:off + length] = raw
    return bytes(image)


def h4_event(code: int, params: bytes) -> bytes:
    return bytes([0x04, code, len(params)]) + params


def ble_test_events() -> bytes:
    """Events a healthy CMAC peer would return, injected by the test rig.

    The real CMAC would emit these after it consumes the host commands; the
    offline rig preloads them because the M0+ image is not executed here.
    """
    reset = h4_event(0x0E, b"\x01\x03\x0c\x00")
    version = h4_event(0x0E, b"\x01\x01\x10\x00"
                            b"\x09\x00\x00\x09\x00\x00\x00\x00")
    addr = h4_event(0x0E, b"\x01\x05\x14\x00"
                         b"\xa3\xa5\xa3\x93\xf2\xff")
    # Advertising sequence: event mask, random address, parameters, data,
    # scan response, enable.  Command Complete returns status 0 and echoes
    # the opcode in little-endian order.
    adv = b"".join(
        h4_event(0x0E, bytes([0x01, op & 0xFF, op >> 8, 0x00]))
        for op in (0x2001, 0x2005, 0x2006, 0x2008, 0x2009, 0x200A)
    )
    return reset + version + addr + adv


def preload_cmi(uc) -> None:
    """Model the post-boot peer: own S2C, already resynced C2S."""
    c2s = struct.pack("<HHHH", CMI_MAGIC, 0, 0, 0) + b"\x00" * 504
    uc.mem_write(CMAC_C2S, c2s)
    events = ble_test_events()
    s2c = struct.pack("<HHHH", CMI_MAGIC, 0, len(events), 0) + events
    s2c += b"\x00" * (504 - len(events))
    uc.mem_write(CMAC_S2C, s2c)


def new_uc(stuck: bool) -> Uc:
    """Map the DA1469x memory windows and model the CMAC startup handshake."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M33)
    for base, size in ((SRAM_BASE, SRAM_SIZE), (ALIAS_BASE, ALIAS_SIZE),
                       (QSPI_ALIAS, QSPI_SIZE), (PERIPH, 0x00100000),
                       # CMAC2SYS / CMAC register block (0x40000010/0x40002000)
                       (0x40000000, 0x00100000),
                       (0xE0000000, 0x00010000),
                       (TRAP & ~0xFFFFF, 0x100000)):
        uc.mem_map(base, size)

    def on_read(uc_: Uc, access: int, address: int, size: int,
                value: int, user_data: object) -> None:
        # The real CMAC moves DATA_BASE away from the value the host wrote;
        # wait_ne() is what detects that the startup code is running.  The
        # read hook runs before the load, so rewriting the word here is
        # visible to the executed instruction.
        if not stuck and address == REG_CMI_DATA_BASE:
            current = struct.unpack("<I", uc_.mem_read(address, 4))[0]
            if current == (CMAC_CODE_BASE & 0x7FFFC):
                uc_.mem_write(address, struct.pack(
                    "<I", (CMAC_CODE_BASE & 0x7FFFC) + 4))
                # Startup code also publishes the shared window.
                uc_.mem_write(REG_CMI_SHARED_BASE,
                              struct.pack("<I", 0x20050800))

    uc.hook_add(UC_HOOK_MEM_READ, on_read)
    return uc


def flash_fixture(uc: Uc, counter_a: int, counter_b: int,
                  records=None, raw_partition=None) -> None:
    """Populate the NVMS partition, the counters and a Pp sentinel."""
    # The OS/RAM rehearsal must never write the product header at 0x0.
    uc.mem_write(QSPI_ALIAS, b"\xA5" * 0x2000)
    if raw_partition is None:
        if records is None:
            records = CAL_RECORDS
        raw_partition = nvms_image(records)
    uc.mem_write(QSPI_ALIAS + NVMS_BASE, raw_partition)
    uc.mem_write(QSPI_ALIAS + counter_a, b"\xFF" * 0x1000)
    uc.mem_write(QSPI_ALIAS + counter_b, b"\xFF" * 0x1000)
    uc.mem_write(QSPI_ALIAS + counter_a, counter_record(1, 1))


def boot_once(os_payload: bytes, jump_bytes: bytes, handoff: bytes,
              cmac: bytes, os_vtor: int, os_sp: int, os_reset: int,
              counter_a: int, counter_b: int, stuck: bool,
              records=None, raw_partition=None) -> Uc:
    """Run trampoline + OS once; `stuck` makes the CMI handshake time out."""
    uc = new_uc(stuck)

    uc.mem_write(os_vtor, os_payload)
    uc.mem_write(CMAC_CODE_BASE, cmac)
    uc.mem_write(CODE, jump_bytes)
    uc.mem_write(HANDOFF_ADDR, handoff)
    flash_fixture(uc, counter_a, counter_b, records, raw_partition)

    uc.reg_write(UC_ARM_REG_MSP, 0x2007D000)
    uc.reg_write(UC_ARM_REG_R0, HANDOFF_ADDR)
    uc.reg_write(UC_ARM_REG_R1, os_vtor)
    uc.reg_write(UC_ARM_REG_R2, os_sp)
    uc.reg_write(UC_ARM_REG_R3, os_reset)

    preload_cmi(uc)

    budget = 40_000_000 if stuck else 4_000_000
    try:
        uc.emu_start(CODE | 1, TRAP, count=budget)
    except UcError as exc:
        print("    fault:", exc, "pc=", hex(uc.reg_read(UC_ARM_REG_PC)))
        print("    result:", [hex(x) for x in
              struct.unpack("<14I", uc.mem_read(RESULT, 56))])
        check("emulation did not fault", False, str(exc))
    return uc


def build_ramboot(addr: int | None = None) -> bytes:
    """Assemble the BLE-to-OS RAM boots shellcode."""
    tag = "" if addr is None else f"-{addr:08x}"
    obj = WORK / f"ramboot{tag}.o"
    raw = WORK / f"ramboot{tag}.bin"
    extra = [] if addr is None else ["--defsym", f"RAMBOOT_ADDR={addr:#x}"]
    run([str(TOOL / "arm-zephyr-eabi-as"), "-mcpu=cortex-m33", "-mthumb",
         *extra, "-o", str(obj), str(HERE / "ramboot.S")])
    run([str(TOOL / "arm-zephyr-eabi-objcopy"), "-O", "binary", "-j",
         ".text", str(obj), str(raw)])
    return raw.read_bytes()


def build_upload_shell() -> bytes:
    """Assemble the SRAM upload gate (M6W)."""
    src = HERE.parent / "2026-12-02-qspi-read" / "upload_shell.S"
    obj = WORK / "upload_shell.o"
    raw = WORK / "upload_shell.bin"
    run([str(TOOL / "arm-zephyr-eabi-as"), "-mcpu=cortex-m33", "-mthumb",
         "-o", str(obj), str(src)])
    run([str(TOOL / "arm-zephyr-eabi-objcopy"), "-O", "binary", "-j",
         ".text", str(obj), str(raw)])
    return raw.read_bytes()


def upload_image(shell: bytes, image: bytes, block: int = 8) -> bytes:
    """Deliver `image` through the real M6B/M6W gate into modelled SRAM.

    The 2021 dispatcher hands the gate only the first 9-byte frame, so the
    transport is one request per BLE message: arm once with M6B, then one
    `W` + 8 bytes per message.  The shell runs for every request exactly as
    it will on the band; stock helpers are replaced by hooks.  Returns the
    bytes read back from the upload window.
    """
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M33)
    uc.mem_map(SRAM_BASE, SRAM_SIZE)
    # The stock helpers are addressed in the internal-flash window; the code
    # hook intercepts them before execution, but the page must be mapped.
    uc.mem_map(0, 0x00200000)
    uc.mem_map(TRAP & ~0xFFFFF, 0x100000)
    uc.mem_write(TRAP, b"\xfe\xe7")
    uc.mem_write(BUF, shell)
    gate_hits = []

    def ret(uc_, value=None):
        if value is not None:
            uc_.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc_.reg_write(UC_ARM_REG_PC, uc_.reg_read(UC_ARM_REG_LR))

    def code(uc_, address, size, user):
        a = address & ~1
        if a == TRAP:
            uc_.emu_stop()
        elif a == GATE_STUB:
            gate_hits.append(a)
            uc_.emu_stop()

    uc.hook_add(UC_HOOK_CODE, code)
    frame = STOCK_STACK + 40

    def request(payload: bytes) -> None:
        uc.mem_write(STOCK_DATA, payload)
        uc.mem_write(frame + 0, bytes([3]))
        uc.mem_write(frame + 4, bytes([1]))
        uc.mem_write(frame + 24, struct.pack("<I", STOCK_DATA))
        uc.mem_write(frame + 28, struct.pack("<I", len(payload)))
        uc.reg_write(UC_ARM_REG_SP, STOCK_STACK)
        uc.reg_write(UC_ARM_REG_LR, TRAP | 1)
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_R6, CH)
        uc.reg_write(UC_ARM_REG_R7, 0x1234)
        uc.emu_start(BUF | 1, TRAP, count=1_000_000)

    request(b"M6B" + struct.pack("<I", 0) + bytes(2))
    for off in range(0, len(image), block):
        data = image[off:off + block]
        if len(data) < block:
            data += b"\xFF" * (block - len(data))
        request(b"W" + data)
    if gate_hits:
        raise SystemExit("upload shell fell through to the real gate")
    return bytes(uc.mem_read(RAM_IMAGE, len(image)))


def boot_ram(os_payload: bytes, shell: bytes, cmac: bytes, os_sp: int,
             os_vtor: int, counter_a: int, counter_b: int,
             stuck: bool = False, records=None, raw_partition=None,
             os_addr: int | None = None,
             shell_addr: int = 0x20060000, setup=None) -> Uc:
    """Run the RAM shellcode from SRAM and let it start the OS image."""
    uc = new_uc(stuck)
    if os_addr is None:
        os_addr = os_vtor

    uc.mem_write(os_addr, os_payload)
    uc.mem_write(CMAC_CODE_BASE, cmac)
    uc.mem_write(shell_addr, shell)
    flash_fixture(uc, counter_a, counter_b, records, raw_partition)
    uc.reg_write(UC_ARM_REG_MSP, 0x2007D000)
    uc.reg_write(UC_ARM_REG_R0, 0xDEAD0000)   # must be ignored
    preload_cmi(uc)
    if setup is not None:
        setup(uc)

    budget = 40_000_000 if stuck else 4_000_000
    try:
        uc.emu_start(shell_addr | 1, TRAP, count=budget)
    except UcError as exc:
        pc = uc.reg_read(UC_ARM_REG_PC)
        print("    fault:", exc, "pc=", hex(pc))
        try:
            print("    bytes@pc:",
                  bytes(uc.mem_read(pc & ~1, 16)).hex(" "))
        except UcError as mem_exc:
            print("    bytes@pc: unreadable:", mem_exc)
        print("    result:", [hex(x) for x in
              struct.unpack("<14I", uc.mem_read(RESULT, 56))])
        check("RAM boot did not fault", False, str(exc))
    return uc


def main() -> int:
    global failures
    WORK.mkdir(parents=True, exist_ok=True)
    print("full stage-1 boot path\n")

    os_fw = build_os()
    handoff, cmac = build_plan(os_fw)
    fields = struct.unpack("<18I", handoff)
    (magic, version, stock, custom, os_base, os_payload, os_vtor, os_size,
     os_sp, os_reset, cmac_src, cmac_size, cmac_load, attempts,
     counter_a, counter_b, _r0, _r1) = fields

    print("\n1. stage-1 plan and CMAC copy")
    check("handoff magic", magic == HANDOFF_MAGIC, hex(magic))
    check("handoff version", version == 1)
    check("stock is B", stock == 0x00400000, hex(stock))
    check("custom is A", custom == 0x00002000, hex(custom))
    check("OS container at A+0x20000", os_base == 0x00022000, hex(os_base))
    check("OS payload alias", os_payload == 0x00022400, hex(os_payload))
    check("OS VTOR alias", os_vtor == 0x16022400, hex(os_vtor))
    check("OS reset is Thumb", os_reset & 1 == 1, hex(os_reset))
    check("attempt counted", attempts == 1, str(attempts))
    check("CMAC source", cmac_src == 0x00552A0C, hex(cmac_src))
    check("CMAC size", cmac_size == 0x16618, hex(cmac_size))
    check("CMAC load address", cmac_load == CMAC_CODE_BASE, hex(cmac_load))
    check("CMAC bytes copied", len(cmac) == cmac_size)
    check("CMAC first word kept",
          struct.unpack_from("<I", cmac, 0)[0] == 0x200046E0,
          hex(struct.unpack_from("<I", cmac, 0)[0]))

    jump = WORK / "stage1_jump.bin"
    run([str(TOOL / "arm-zephyr-eabi-as"), "-mcpu=cortex-m33", "-mthumb",
         "-o", str(WORK / "stage1_jump.o"),
         str(ROOT / "firmware/app/src/stage1_jump.S")])
    run([str(TOOL / "arm-zephyr-eabi-objcopy"), "-O", "binary", "-j", ".text",
         str(WORK / "stage1_jump.o"), str(jump)])
    jump_bytes = jump.read_bytes()
    os_payload_bytes = os_fw.read_bytes()[0x400:]

    print("\n2. trampoline -> OS -> CMAC boot (healthy)")
    uc = boot_once(os_payload_bytes, jump_bytes, handoff, cmac, os_vtor,
                   os_sp, os_reset, counter_a, counter_b, stuck=False)
    result = struct.unpack("<14I", uc.mem_read(RESULT, 56))
    check("OS saw the handoff magic", result[0] == HANDOFF_MAGIC,
          hex(result[0]))
    check("OS saw its VTOR", result[1] == os_vtor, hex(result[1]))
    check("OS saw attempt 1", result[2] == 1, str(result[2]))
    check("OS saw CMAC size", result[3] == cmac_size, hex(result[3]))
    check("OS saw CMAC first word", result[4] == 0x200046E0, hex(result[4]))
    check("cmac_boot returned 0", result[8] == 0, str(result[8]))
    check("OS mark_healthy returned 0", result[5] == 0, str(result[5]))
    check("OS success marker", result[6] == MARKER_OK, hex(result[6]))
    # 11 = BLE_HCI_ADVERTISING in ble_hci.h.
    check("BLE reached ADVERTISING", result[12] == 11, str(result[12]))
    check("BLE last status is zero", result[13] == 0, str(result[13]))
    check("OS kept the handoff pointer", result[7] == HANDOFF_ADDR,
          hex(result[7]))
    check("VTOR points at the OS table",
          struct.unpack("<I", uc.mem_read(0xE000ED08, 4))[0] == os_vtor)
    msp = uc.reg_read(UC_ARM_REG_MSP)
    check("MSP is inside the OS stack", os_sp - 0x1000 < msp <= os_sp,
          hex(msp))
    check("interrupts are masked", uc.reg_read(UC_ARM_REG_PRIMASK) == 1)
    check("PC is inside the OS",
          os_vtor <= uc.reg_read(UC_ARM_REG_PC) < os_vtor + len(os_payload_bytes),
          hex(uc.reg_read(UC_ARM_REG_PC)))

    print("\n2b. RAM boot: shellcode -> OS image at 0x16022400 (no flash)")
    os_ram_fw = build_os(ram_boot=True)
    os_ram_payload = os_ram_fw.read_bytes()[0x400:]
    ram_shell = build_ramboot()
    check("RAM shellcode assembled", 0 < len(ram_shell) <= 0x280,
          f"{len(ram_shell)} bytes")
    check("RAM OS vector table", struct.unpack_from(
        "<I", os_ram_payload, 0)[0] == os_sp)
    uc_ram = boot_ram(os_ram_payload, ram_shell, cmac, os_sp, os_vtor,
                      counter_a, counter_b)
    ram = struct.unpack("<14I", uc_ram.mem_read(RESULT, 56))
    check("RAM OS used the compiled-in handoff",
          ram[0] == HANDOFF_MAGIC, hex(ram[0]))
    check("RAM OS saw VTOR 0x16022400", ram[1] == os_vtor, hex(ram[1]))
    check("RAM OS attempts is zero", ram[2] == 0, str(ram[2]))
    check("RAM OS CMAC size", ram[3] == cmac_size, hex(ram[3]))
    check("RAM OS CMAC first word", ram[4] == 0x200046E0, hex(ram[4]))
    check("RAM cmac_boot returned 0", ram[8] == 0, str(ram[8]))
    check("RAM boot reports success", ram[5] == 0, str(ram[5]))
    check("RAM boot marker", ram[6] == MARKER_OK, hex(ram[6]))
    check("RAM BLE reached ADVERTISING", ram[12] == 11, str(ram[12]))
    check("RAM BLE status zero", ram[13] == 0, str(ram[13]))
    check("RAM boot ignored the caller's r0",
          ram[7] != 0 and ram[7] != 0xDEAD0000, hex(ram[7]))
    check("RAM shell switched VTOR",
          struct.unpack("<I", uc_ram.mem_read(0xE000ED08, 4))[0] == os_vtor)
    check("RAM shell switched MSP",
          os_sp - 0x1000 < uc_ram.reg_read(UC_ARM_REG_MSP) <= os_sp,
          hex(uc_ram.reg_read(UC_ARM_REG_MSP)))
    check("RAM boot kept interrupts masked",
          uc_ram.reg_read(UC_ARM_REG_PRIMASK) == 1)
    ram_a = bytes(uc_ram.mem_read(QSPI_ALIAS + counter_a, 16))
    check("RAM boot left counter A untouched",
          struct.unpack_from("<II", ram_a, 4) == (1, 1), ram_a[:12].hex())
    check("RAM boot left counter A CRC valid",
          struct.unpack_from("<H", ram_a, 12)[0] == crc16(ram_a[:12]))
    check("RAM boot left counter B erased",
          bytes(uc_ram.mem_read(QSPI_ALIAS + counter_b, 16)) ==
          b"\xFF" * 16)
    check("RAM boot never wrote Pp",
          bytes(uc_ram.mem_read(QSPI_ALIAS, 0x2000)) ==
          b"\xA5" * 0x2000)

    print("\n2c. RAM boot with a dead CMAC: no advertising, no flash writes")
    uc_dead = boot_ram(os_ram_payload, ram_shell, cmac, os_sp, os_vtor,
                       counter_a, counter_b, stuck=True)
    dead = struct.unpack("<14I", uc_dead.mem_read(RESULT, 56))
    check("dead-CMAC boot does not claim success",
          dead[6] == MARKER_FAIL, hex(dead[6]))
    check("dead-CMAC boot did not advertise", dead[12] == 0, str(dead[12]))
    dead_a = bytes(uc_dead.mem_read(QSPI_ALIAS + counter_a, 16))
    check("dead-CMAC boot left counter A untouched",
          struct.unpack_from("<II", dead_a, 4) == (1, 1),
          dead_a[:12].hex())
    check("dead-CMAC boot left counter B erased",
          bytes(uc_dead.mem_read(QSPI_ALIAS + counter_b, 16)) ==
          b"\xFF" * 16)

    print("\n2d. BLE upload -> SRAM OS -> RAM boot (no flash writes)")
    ram_fw = build_os(link_ram=True)
    ram_link_payload = ram_fw.read_bytes()[0x400:]
    ram_sp, ram_reset = struct.unpack_from("<II", ram_link_payload, 0)
    check("RAM-linked OS is at 0x20063800",
          RAM_IMAGE <= (ram_reset & ~1) < RAM_IMAGE + RAM_IMAGE_SIZE,
          hex(ram_reset))
    check("RAM-linked OS image fits 14 KiB",
          len(ram_link_payload) < RAM_IMAGE_SIZE, str(len(ram_link_payload)))
    check("RAM-linked OS keeps the same stack top", ram_sp == 0x2007E000,
          hex(ram_sp))

    upload_shell = build_upload_shell()
    check("upload shell fits below the fake vtable",
          0 < len(upload_shell) <= 0x200, f"{len(upload_shell)} bytes")
    uploaded = upload_image(upload_shell, ram_link_payload)
    check("BLE block upload matches the RAM image",
          uploaded == ram_link_payload,
          f"{len(uploaded)}/{len(ram_link_payload)} bytes, first diff "
          + next((f"{i:#x}" for i in range(min(len(uploaded),
                                               len(ram_link_payload)))
                  if uploaded[i] != ram_link_payload[i]), "none"))

    ramboot_ram = build_ramboot(RAM_IMAGE)
    check("RAM boot shell targets 0x20063800",
          struct.pack("<I", RAM_IMAGE) in ramboot_ram,
          f"{len(ramboot_ram)} bytes")
    uc_ramup = boot_ram(uploaded, ramboot_ram, cmac, ram_sp, RAM_IMAGE,
                        counter_a, counter_b, os_addr=RAM_IMAGE,
                        shell_addr=BUF)
    up = struct.unpack("<14I", uc_ramup.mem_read(RESULT, 56))
    check("uploaded OS used the compiled-in handoff",
          up[0] == HANDOFF_MAGIC, hex(up[0]))
    check("uploaded OS saw VTOR 0x20063800", up[1] == RAM_IMAGE,
          hex(up[1]))
    check("uploaded OS cmac_boot returned 0", up[8] == 0, str(up[8]))
    check("uploaded OS reports success", up[5] == 0, str(up[5]))
    check("uploaded OS marker", up[6] == MARKER_OK, hex(up[6]))
    check("uploaded OS reached ADVERTISING", up[12] == 11, str(up[12]))
    check("uploaded OS BLE status zero", up[13] == 0, str(up[13]))
    check("uploaded OS switched VTOR",
          struct.unpack("<I", uc_ramup.mem_read(0xE000ED08, 4))[0] ==
          RAM_IMAGE)
    up_a = bytes(uc_ramup.mem_read(QSPI_ALIAS + counter_a, 16))
    check("uploaded OS left counter A untouched",
          struct.unpack_from("<II", up_a, 4) == (1, 1), up_a[:12].hex())
    check("uploaded OS left counter B erased",
          bytes(uc_ramup.mem_read(QSPI_ALIAS + counter_b, 16)) ==
          b"\xFF" * 16)
    check("uploaded OS never wrote Pp",
          bytes(uc_ramup.mem_read(QSPI_ALIAS, 0x2000)) == b"\xA5" * 0x2000)

    print("\n3. CMAC CMI state after boot")
    reg = lambda addr: struct.unpack("<I", uc.mem_read(addr, 4))[0]
    check("CMI code base", reg(REG_CMI_CODE_BASE) == CMAC_CODE_BASE,
          hex(reg(REG_CMI_CODE_BASE)))
    check("CMI data base moved", reg(REG_CMI_DATA_BASE) ==
          (CMAC_CODE_BASE & 0x7FFFC) + 4, hex(reg(REG_CMI_DATA_BASE)))
    check("CMI shared base", reg(REG_CMI_SHARED_BASE) == 0x20050800,
          hex(reg(REG_CMI_SHARED_BASE)))
    check("CMI end", reg(REG_CMI_END) == 0x20050BFF,
          hex(reg(REG_CMI_END)))
    param = bytes(uc.mem_read(CMAC_IMG_PARAM, 0x28))
    check("image parameter flag cleared", param[0] == 0, hex(param[0]))
    check("calibration 0x07 from store",
          struct.unpack_from("<H", param, 0x0A)[0] == 0x1234,
          param[0x0A:0x0C].hex())
    check("calibration 0x40 from store",
          struct.unpack_from("<H", param, 0x12)[0] == 0x5678,
          param[0x12:0x14].hex())
    check("calibration 0x41 from store", param[0x14] == 0x9A,
          hex(param[0x14]))
    check("calibration 0x42 from store", param[0x15] == 0xBC,
          hex(param[0x15]))
    check("calibration 0x43 from store",
          struct.unpack_from("<H", param, 0x16)[0] == 0xDEF0,
          param[0x16:0x18].hex())
    check("calibration 0x44 from store",
          struct.unpack_from("<H", param, 0x18)[0] == 0x1122,
          param[0x18:0x1A].hex())
    fixed = struct.unpack_from("<H", param, 0x0C)[0]
    check("fixed parameter 0x0106", fixed == 0x0106,
          f"{fixed:#06x} {param[0x0C:0x0E].hex()}")
    check("TRNG seed written",
          struct.unpack("<I", uc.mem_read(CMAC_SEED_ADDR, 4))[0] == CMAC_SEED,
          hex(struct.unpack("<I", uc.mem_read(CMAC_SEED_ADDR, 4))[0]))
    check("CMAC image vector intact",
          struct.unpack("<I", uc.mem_read(CMAC_CODE_BASE, 4))[0] ==
          0x200046E0)
    check("OS recorded the CMAC word", result[9] == 0x45230800,
          hex(result[9]))
    check("OS recorded the seed", result[10] == CMAC_SEED, hex(result[10]))
    check("shared flag from record 0x11",
          uc.mem_read(CMAC_SHARED, 1)[0] == 1,
          hex(uc.mem_read(CMAC_SHARED, 1)[0]))
    check("queue word 0 published",
          struct.unpack("<I", uc.mem_read(CMAC_SHARED + 0x20, 4))[0] ==
          0x0084FFE8,
          hex(struct.unpack("<I", uc.mem_read(CMAC_SHARED + 0x20, 4))[0]))
    check("queue word 1 published",
          struct.unpack("<I", uc.mem_read(CMAC_SHARED + 0x24, 4))[0] ==
          0x008501E8,
          hex(struct.unpack("<I", uc.mem_read(CMAC_SHARED + 0x24, 4))[0]))
    check("flag_notify saw the inverse", result[11] == 0x100,
          hex(result[11]))

    print("\n4. OS reset the A/B counter after a healthy boot")
    a = uc.mem_read(QSPI_ALIAS + counter_a, 16)
    b = uc.mem_read(QSPI_ALIAS + counter_b, 16)
    seq_a, count_a = struct.unpack_from("<II", a, 4)
    seq_b, count_b = struct.unpack_from("<II", b, 4)
    check("counter A still has the attempt", (seq_a, count_a) == (1, 1),
          f"seq={seq_a} count={count_a}")
    check("counter B has the healthy record", (seq_b, count_b) == (2, 0),
          f"seq={seq_b} count={count_b}")
    check("counter B CRC valid",
          struct.unpack_from("<H", b, 12)[0] == crc16(b[:12]))

    print("\n5. stuck CMAC: the image is NOT marked healthy")
    uc_bad = boot_once(os_payload_bytes, jump_bytes, handoff, cmac, os_vtor,
                       os_sp, os_reset, counter_a, counter_b, stuck=True)
    bad = struct.unpack("<14I", uc_bad.mem_read(RESULT, 56))
    check("cmac_boot timed out", bad[8] == 0xFFFFFFFE, hex(bad[8]))
    check("mark_healthy was not called", bad[5] == 0xFFFFFF9C, str(bad[5]))
    check("OS failure marker", bad[6] == MARKER_FAIL, hex(bad[6]))
    check("BLE did not advertise after a dead CMAC", bad[12] != 11,
          str(bad[12]))
    a = uc_bad.mem_read(QSPI_ALIAS + counter_a, 16)
    b = uc_bad.mem_read(QSPI_ALIAS + counter_b, 16)
    check("counter A keeps the attempt",
          struct.unpack_from("<II", a, 4) == (1, 1))
    check("counter B still erased", b[:2] == b"\xFF\xFF", b[:2].hex())
    check("CMI data base stayed stuck",
          struct.unpack("<I", uc_bad.mem_read(REG_CMI_DATA_BASE, 4))[0] ==
          (CMAC_CODE_BASE & 0x7FFFC))

    print("\n6. uncommitted calibration 0x07: 0x32 fallback, still healthy")
    flagged = dict(CAL_RECORDS)
    flagged[0x07] = b"\x34\x12\x01"
    uc_flag = boot_once(os_payload_bytes, jump_bytes, handoff, cmac,
                        os_vtor, os_sp, os_reset, counter_a, counter_b,
                        stuck=False, records=flagged)
    flag = struct.unpack("<14I", uc_flag.mem_read(RESULT, 56))
    fparam = bytes(uc_flag.mem_read(CMAC_IMG_PARAM, 0x28))
    check("flagged 0x07 still boots the radio", flag[8] == 0, str(flag[8]))
    check("flagged 0x07 uses 0x32",
          struct.unpack_from("<H", fparam, 0x0A)[0] == 0x32,
          fparam[0x0A:0x0C].hex())
    check("flagged 0x07 keeps other records",
          struct.unpack_from("<H", fparam, 0x12)[0] == 0x5678,
          fparam[0x12:0x14].hex())
    check("flagged 0x07 still marks healthy", flag[6] == MARKER_OK,
          hex(flag[6]))

    print("\n7. erased partition: stock fallbacks, image defaults")
    uc_erased = boot_once(os_payload_bytes, jump_bytes, handoff, cmac,
                          os_vtor, os_sp, os_reset, counter_a, counter_b,
                          stuck=False, records={})
    erased = struct.unpack("<14I", uc_erased.mem_read(RESULT, 56))
    eparam = bytes(uc_erased.mem_read(CMAC_IMG_PARAM, 0x28))
    check("erased partition still boots the radio", erased[8] == 0,
          str(erased[8]))
    check("erased 0x07 uses 0x32",
          struct.unpack_from("<H", eparam, 0x0A)[0] == 0x32,
          eparam[0x0A:0x0C].hex())
    check("erased 0x40 keeps the image default",
          struct.unpack_from("<H", eparam, 0x12)[0] == 0x01F4,
          eparam[0x12:0x14].hex())
    check("erased 0x43 keeps the image default",
          struct.unpack_from("<H", eparam, 0x16)[0] == 0x0014,
          eparam[0x16:0x18].hex())

    print("\n8. erased record 0x11: no flag/notify, boot still healthy")
    no11r = dict(CAL_RECORDS)
    del no11r[0x11]
    uc_no11 = boot_once(os_payload_bytes, jump_bytes, handoff, cmac,
                        os_vtor, os_sp, os_reset, counter_a, counter_b,
                        stuck=False, records=no11r)
    no11 = struct.unpack("<14I", uc_no11.mem_read(RESULT, 56))
    check("erased 0x11 boots the radio", no11[8] == 0, str(no11[8]))
    check("shared flag stays zero",
          uc_no11.mem_read(CMAC_SHARED, 1)[0] == 0,
          hex(uc_no11.mem_read(CMAC_SHARED, 1)[0]))
    check("flag_notify not called for an erased record", no11[11] == 0,
          hex(no11[11]))
    check("queues still published",
          struct.unpack("<I", uc_no11.mem_read(CMAC_SHARED + 0x20, 4))[0] ==
          0x0084FFE8)
    check("erased 0x11 still marks healthy", no11[6] == MARKER_OK,
          hex(no11[6]))

    print("\n9. real 2026-12-03 partition-2 dump")
    if LIVE_DUMP.exists():
        image = LIVE_DUMP.read_bytes()
        uc_live = boot_once(os_payload_bytes, jump_bytes, handoff, cmac,
                            os_vtor, os_sp, os_reset, counter_a, counter_b,
                            stuck=False, raw_partition=image)
        live = struct.unpack("<14I", uc_live.mem_read(RESULT, 56))
        lparam = bytes(uc_live.mem_read(CMAC_IMG_PARAM, 0x28))
        check("real dump is 4 KB", len(image) == 0x1000, str(len(image)))
        check("real dump boots the radio", live[8] == 0, str(live[8]))
        check("real dump 0x07 -> 0x32",
              struct.unpack_from("<H", lparam, 0x0A)[0] == 0x32,
              lparam[0x0A:0x0C].hex())
        check("real dump 0x40 -> image default",
              struct.unpack_from("<H", lparam, 0x12)[0] == 0x01F4,
              lparam[0x12:0x14].hex())
        check("real dump 0x11 -> no flag/notify", live[11] == 0,
              hex(live[11]))
        check("real dump still marks healthy", live[6] == MARKER_OK,
              hex(live[6]))
    else:
        print(f"  SKIP: {LIVE_DUMP} not found")

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

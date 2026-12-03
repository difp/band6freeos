#!/usr/bin/env python3
"""Host test for dump_shell.S (no band involved).

Runs the real shellcode blob under Unicorn with the same ABI the dispatcher
uses at 0x51ad0:

  r0 = frame value, r4 = raw-frame object, r6 = CH, r7 = handle, lr = return

The three far calls are stubbed: memcpy (0x1496d2) is executed by the host,
the response builder (0x516e0) records its arguments, and the real gate
(0x132a4) records that the fallback was taken.  The test covers a dump, a
zero length (full chunk), the end-of-flash clamp, an out-of-range request,
a non-magic frame and the restore command.

Usage:
    python3 poc_dump.py [payload.bin]
"""

from __future__ import annotations

import pathlib
import struct
import sys

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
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
    UC_ARM_REG_SP,
)

HERE = pathlib.Path(__file__).parent
DEFAULT_PAYLOAD = "/tmp/opencode/payload.bin"

FLASH_BASE = 0x0000_0000
FLASH_ALIAS = 0x3600_0000
FLASH_SIZE = 0x0024_0000
FLASH_ALIAS_SIZE = 0x0200_0000   # the whole 32 MiB QSPI part
SRAM_BASE = 0x2000_0000
SRAM_SIZE = 0x0008_0000
SENTINEL = 0x2007_FFF0

BUF = 0x2005_B84C
CH = 0x2005_BAF4
CH_VT = CH + 0x120
REAL_VT = 0x2000_DC38
FAKE_VT = BUF + 0x200

MEMCPY = 0x0014_96D2
SEND = 0x0005_16E0
CRC32 = 0x0005_2424
REAL_GATE = 0x0001_32A4
CRC_TABLE = 0x0019_4A44
IMAGE_SIZE = 0x0023_1644


def w32(uc: Uc, addr: int, val: int) -> None:
    uc.mem_write(addr, struct.pack("<I", val))


def r32(uc: Uc, addr: int) -> int:
    return struct.unpack("<I", uc.mem_read(addr, 4))[0]


def parsed_frame(uc: Uc, frame_sp: int, payload_addr: int, payload: bytes) -> None:
    """Write the dispatcher's parsed-frame struct at frame_sp + 40."""
    st = bytearray(32)
    st[0] = 3                 # type
    st[2:4] = struct.pack("<H", 0x0040)
    st[4] = 0x07              # flags: first + last
    st[8:12] = struct.pack("<I", 5)
    st[24:28] = struct.pack("<I", payload_addr)
    st[28:32] = struct.pack("<I", len(payload))
    uc.mem_write(frame_sp + 40, bytes(st))


def setup(uc: Uc, shell: bytes) -> None:
    uc.mem_write(BUF, shell)
    w32(uc, FAKE_VT, BUF | 1)
    w32(uc, FAKE_VT + 4, 0x132E5)
    w32(uc, CH_VT, FAKE_VT)

    # Fill the QSPI alias with an address-derived pattern.
    pattern = bytearray(FLASH_SIZE)
    for off in range(0, FLASH_SIZE, 4):
        struct.pack_into("<I", pattern, off, (0xA5000000 | off) & 0xFFFFFFFF)
    uc.mem_write(FLASH_ALIAS, bytes(pattern))


class Harness:
    def __init__(self, payload: bytes):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.uc.mem_map(FLASH_BASE, FLASH_SIZE)
        self.uc.mem_write(FLASH_BASE, payload[:FLASH_SIZE])
        self.uc.mem_map(FLASH_ALIAS, FLASH_ALIAS_SIZE)
        self.uc.mem_map(SRAM_BASE, SRAM_SIZE)
        self.uc.mem_map(0x5000_0000, 0x0010_0000)

        self.sends: list[tuple] = []
        self.gates: list[int] = []
        self.crcs: list[tuple] = []
        self.table = [struct.unpack_from("<I", payload, CRC_TABLE + 4 * i)[0]
                      for i in range(256)]
        self.stopped = False
        self._install_hooks()

    def crc32(self, data: bytes) -> int:
        crc = 0xFFFF_FFFF
        for byte in data:
            crc = self.table[(crc ^ byte) & 0xFF] ^ (crc >> 8)
        return crc ^ 0xFFFF_FFFF

    # ---- stubs -----------------------------------------------------
    def _install_hooks(self) -> None:
        uc = self.uc

        def skip(addr, result=None):
            def hook(uc_, _addr, _size, _ud):
                if result is not None:
                    uc_.reg_write(UC_ARM_REG_R0, result)
                lr = uc_.reg_read(UC_ARM_REG_LR)
                uc_.reg_write(UC_ARM_REG_PC, lr | 1)
            return hook

        def memcpy_hook(uc_, _addr, _size, _ud):
            dst = uc_.reg_read(UC_ARM_REG_R0)
            src = uc_.reg_read(UC_ARM_REG_R1)
            n = uc_.reg_read(UC_ARM_REG_R2)
            uc_.mem_write(dst, bytes(uc_.mem_read(src, n)))
            lr = uc_.reg_read(UC_ARM_REG_LR)
            uc_.reg_write(UC_ARM_REG_PC, lr | 1)

        def send_hook(uc_, _addr, _size, _ud):
            sp = uc_.reg_read(UC_ARM_REG_SP)
            self.sends.append((
                uc_.reg_read(UC_ARM_REG_R0),
                uc_.reg_read(UC_ARM_REG_R1),
                uc_.reg_read(UC_ARM_REG_R2),
                uc_.reg_read(UC_ARM_REG_R3),
                struct.unpack("<I", uc_.mem_read(sp, 4))[0],
                struct.unpack("<I", uc_.mem_read(sp + 4, 4))[0],
                struct.unpack("<I", uc_.mem_read(sp + 8, 4))[0],
            ))
            uc_.reg_write(UC_ARM_REG_R0, 1)
            lr = uc_.reg_read(UC_ARM_REG_LR)
            uc_.reg_write(UC_ARM_REG_PC, lr | 1)

        def gate_hook(uc_, _addr, _size, _ud):
            self.gates.append(uc_.reg_read(UC_ARM_REG_R0))
            uc_.reg_write(UC_ARM_REG_R0, 1)
            lr = uc_.reg_read(UC_ARM_REG_LR)
            uc_.reg_write(UC_ARM_REG_PC, lr | 1)

        def crc_hook(uc_, _addr, _size, _ud):
            seed = uc_.reg_read(UC_ARM_REG_R0)
            src = uc_.reg_read(UC_ARM_REG_R1)
            n = uc_.reg_read(UC_ARM_REG_R2)
            self.crcs.append((seed, src, n))
            crc = 0xFFFF_FFFF
            data = bytes(uc_.mem_read(src, n))
            for byte in data:
                crc = self.table[(crc ^ byte) & 0xFF] ^ (crc >> 8)
            uc_.reg_write(UC_ARM_REG_R0, crc)   # shellcode inverts it
            lr = uc_.reg_read(UC_ARM_REG_LR)
            uc_.reg_write(UC_ARM_REG_PC, lr | 1)

        def sentinel_hook(uc_, addr, _size, _ud):
            if addr in (SENTINEL, SENTINEL | 1):
                self.stopped = True
                uc_.emu_stop()

        uc.hook_add(UC_HOOK_CODE, memcpy_hook, begin=MEMCPY, end=MEMCPY)
        uc.hook_add(UC_HOOK_CODE, send_hook, begin=SEND, end=SEND)
        uc.hook_add(UC_HOOK_CODE, gate_hook, begin=REAL_GATE, end=REAL_GATE)
        uc.hook_add(UC_HOOK_CODE, crc_hook, begin=CRC32, end=CRC32)
        uc.hook_add(UC_HOOK_CODE, sentinel_hook,
                    begin=SENTINEL & ~1, end=SENTINEL | 1)

    # ---- execution -------------------------------------------------
    def call(self, shell: bytes, payload: bytes, value: int = 5) -> dict:
        uc = self.uc
        setup(uc, shell)
        self.sends.clear()
        self.gates.clear()
        self.crcs.clear()
        self.stopped = False

        frame_sp = 0x2001_0448
        payload_addr = 0x2005_C200
        uc.mem_write(payload_addr, payload)
        # The raw-frame object in r4 has already been freed by 0x519d8; give
        # it a poisoned value so an accidental dereference fails loudly.
        w32(uc, 0x2005_C000, 0xDEAD_BEEF)
        w32(uc, 0x2005_C004, 0)
        parsed_frame(uc, frame_sp, payload_addr, payload)

        uc.reg_write(UC_ARM_REG_SP, frame_sp)
        uc.reg_write(UC_ARM_REG_R0, value)
        uc.reg_write(UC_ARM_REG_R4, 0x2005_C000)
        uc.reg_write(UC_ARM_REG_R5, value)
        uc.reg_write(UC_ARM_REG_R6, CH)
        uc.reg_write(UC_ARM_REG_R7, 0x0040)
        uc.reg_write(UC_ARM_REG_R8, 0x8888_8888)
        uc.reg_write(UC_ARM_REG_R9, 0x9999_9999)
        uc.reg_write(UC_ARM_REG_R10, 0xAAAA_AAAA)
        uc.reg_write(UC_ARM_REG_R11, 0xBBBB_BBBB)
        uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
        before = {r: uc.reg_read(r) for r in
                  (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                   UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
                   UC_ARM_REG_R10, UC_ARM_REG_R11)}
        uc.emu_start(BUF | 1, SENTINEL | 1)
        if not self.stopped:
            raise RuntimeError("shellcode did not return")
        after = {r: uc.reg_read(r) for r in before}
        if before != after:
            raise AssertionError(f"callee-saved registers changed: {before} -> {after}")
        if uc.reg_read(UC_ARM_REG_SP) != frame_sp:
            raise AssertionError(f"SP not restored: {uc.reg_read(UC_ARM_REG_SP):#x}")

        return {
            "sends": list(self.sends),
            "gates": list(self.gates),
            "crcs": list(self.crcs),
            "ch_vt": r32(uc, CH_VT),
        }


def request(addr: int, length: int) -> bytes:
    return b"M6D" + struct.pack("<IH", addr, length)


def check_dump(h: Harness, shell: bytes, addr: int, length: int,
               expect_len: int) -> None:
    res = h.call(shell, request(addr, length))
    assert not res["gates"], "real gate called for a dump"
    assert len(res["sends"]) == 1, res["sends"]
    handle, value, cmd, buf, n, a, b = res["sends"][0]
    assert (handle, value, cmd, a, b) == (0x40, 5, 0x32, 0, 0)
    assert n == expect_len + 8, (n, expect_len)
    body = bytes(h.uc.mem_read(buf, n))
    assert body[:4] == b"M6D1", body[:8]
    got_addr = struct.unpack("<I", body[4:8])[0]
    assert got_addr == addr, (got_addr, addr)
    want = bytes(h.uc.mem_read(FLASH_ALIAS + addr, expect_len))
    assert body[8:] == want, "data mismatch"
    assert res["ch_vt"] == FAKE_VT, "dump must keep the hook"
    print(f"  dump addr={addr:#08x} len={length} -> {expect_len} bytes ok")


def main(argv: list[str]) -> int:
    payload_path = argv[1] if len(argv) > 1 else DEFAULT_PAYLOAD
    payload = pathlib.Path(payload_path).read_bytes()
    shell = (HERE / "dump_shell.bin").read_bytes()
    assert len(shell) <= 0x200, f"shellcode overlaps the fake vtable: {len(shell)}"
    print(f"shellcode: {len(shell)} bytes, fake vtable at BUF+0x200")

    h = Harness(payload)

    print("case 1: normal dump")
    check_dump(h, shell, 0x1234, 32, 32)

    print("case 2: zero length -> full chunk")
    check_dump(h, shell, 0x2000, 0, 1016)

    print("case 3: end-of-flash clamp")
    check_dump(h, shell, 0x0200_0000 - 16, 64, 16)

    print("case 4: non-magic frame falls back to the real gate")
    res = h.call(shell, b"XXXX\x00\x00\x00\x00\x00")
    assert res["gates"] == [5], res["gates"]
    assert not res["sends"], res["sends"]
    assert res["ch_vt"] == FAKE_VT
    print("  real gate called with value 5, no dump")

    print("case 5: out-of-range address is rejected")
    res = h.call(shell, request(0x0200_0000, 16))
    assert res["gates"] == [5], res["gates"]
    assert not res["sends"], res["sends"]
    print("  real gate called, no QSPI access")

    print("case 6: 'M6S' restores the real vtable")
    res = h.call(shell, b"M6S\x00\x00\x00\x00\x00\x00")
    assert not res["gates"] and not res["sends"]
    assert res["ch_vt"] == REAL_VT, hex(res["ch_vt"])
    print(f"  CH+0x120 = {REAL_VT:#x}")

    print("case 7: 'M6V' CRCs the official image range")
    res = h.call(shell, b"M6V" + struct.pack("<IH", 0x400000, 0))
    assert not res["gates"] and len(res["sends"]) == 1, res
    handle, value, cmd, buf, n, a, b = res["sends"][0]
    assert (handle, value, cmd, n) == (0x40, 5, 0x32, 12)
    body = bytes(h.uc.mem_read(buf, 12))
    assert body[:4] == b"M6C1"
    assert struct.unpack_from("<I", body, 4)[0] == 0x400000
    want = h.crc32(bytes(h.uc.mem_read(FLASH_ALIAS + 0x400000, IMAGE_SIZE)))
    assert struct.unpack_from("<I", body, 8)[0] == want
    assert res["crcs"] == [(0xFFFF_FFFF, FLASH_ALIAS + 0x400000, IMAGE_SIZE)]
    print(f"  crc={want:08x} over {IMAGE_SIZE:#x} bytes ok")

    print("case 8: 'M6V' past the end of flash is rejected")
    res = h.call(shell, b"M6V" + struct.pack("<IH", 0x0200_0000 - 0x1000, 0))
    assert res["gates"] == [5] and not res["sends"] and not res["crcs"]
    print("  real gate called, no CRC")

    print("PASS: dump shellcode behaves as designed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

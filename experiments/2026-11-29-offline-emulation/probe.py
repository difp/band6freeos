#!/usr/bin/env python3
"""Offline probe: run a function from the stock Mi Band 6 payload under Unicorn.

Nothing here talks to the band.  The point is to build a harness in which the
DFU parsers can be exercised (and later fuzzed) without touching hardware.

Usage:
    python3 probe.py /tmp/opencode/payload.bin

The image is linked so that file offset == address, and the QSPI flash is
memory-mapped at 0, so the payload is simply mapped at address 0.
"""

from __future__ import annotations

import struct
import sys

from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_MODE_THUMB,
    Uc,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

FLASH_BASE = 0x0000_0000
FLASH_SIZE = 0x0024_0000  # 2.25 MiB, comfortably above the payload
SRAM_BASE = 0x2000_0000
SRAM_SIZE = 0x0008_0000  # 512 KiB
SRAM_TOP = SRAM_BASE + SRAM_SIZE - 0x100
# A small mapped page that holds `b .`; returning to it stops emulation.
TRAP_BASE = 0x0FF0_0000
ARG_REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)


class Machine:
    def __init__(self, image: bytes) -> None:
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.mem_map(FLASH_BASE, FLASH_SIZE)
        self.uc.mem_map(SRAM_BASE, SRAM_SIZE)
        self.uc.mem_map(TRAP_BASE, 0x1000)
        self.uc.mem_write(TRAP_BASE, b"\xfe\xe7")  # b .
        self.uc.mem_write(FLASH_BASE, image)
        self.uc.reg_write(UC_ARM_REG_SP, SRAM_TOP)
        self.trace: list[int] = []
        self._trace_enabled = False
        self.uc.hook_add(UC_HOOK_CODE, self._on_code)

    def call(self, addr: int, *args: int, trace: bool = False) -> int:
        """Call a Thumb function with up to four arguments; return r0."""
        self.trace.clear()
        self._trace_enabled = trace
        for reg, value in zip(ARG_REGS, args):
            self.uc.reg_write(reg, value & 0xFFFF_FFFF)
        self.uc.reg_write(UC_ARM_REG_LR, TRAP_BASE | 1)
        self.uc.emu_start(addr | 1, 0, count=2_000_000)
        self._trace_enabled = False
        return self.uc.reg_read(UC_ARM_REG_R0)

    def _on_code(self, uc, address, _size, _user):
        if address == TRAP_BASE:
            uc.emu_stop()
        elif self._trace_enabled:
            self.trace.append(address)


def read_u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else "/tmp/opencode/payload.bin"
    image = open(path, "rb").read()
    m = Machine(image)

    # The module registry is a table of {u32 type, u32 table} pairs at
    # 0x194ec0.  The lookup function 0x525f8 maps a file type to its table.
    expected = {
        0x00: 0x195C38,  # firmware
        0x01: 0x195E88,  # font
        0x02: 0x195F34,  # resources
        0x82: 0x195ED4,  # resources, compressed
        0x08: 0x195A60,  # watchface / UIHH
    }
    ok = True
    for file_type, table in expected.items():
        got = m.call(0x525F8, file_type)
        good = got == table
        ok = ok and good
        print(f"module type 0x{file_type:02x} -> 0x{got:08x} "
              f"(want 0x{table:08x}) {'ok' if good else 'MISMATCH'}")

    got = m.call(0x525F8, 0x77)
    good = got == 0
    ok = ok and good
    print(f"module type 0x77 -> 0x{got:08x} (want 0x00000000) "
          f"{'ok' if good else 'MISMATCH'}")

    # Sanity check that the trace really covers the function body.
    got = m.call(0x525F8, 0x00, trace=True)
    body = [hex(a) for a in m.trace]
    print(f"trace for type 0x00: {len(body)} insns, r0=0x{got:08x}")

    print("emulation:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

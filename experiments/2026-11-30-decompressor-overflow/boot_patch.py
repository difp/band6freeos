#!/usr/bin/env python3
"""Patch the system-register instructions Unicorn cannot decode.

Unicorn's ARM core rejects `mrs`/`msr` for PRIMASK, BASEPRI and FAULTMASK.
The firmware uses them only for critical sections, which are irrelevant in a
single-threaded emulator, so they are rewritten to NOPs (MRS also writes 0 to
its destination).  Only instructions that capstone confirms are patched.

Usage:
    python3 boot_patch.py payload.bin payload_patched.bin
"""

from __future__ import annotations

import re
import sys

import capstone

CODE_END = None  # whole image: SRAM code is copied from .data
MSR_SPECIAL = {"primask", "basepri", "faultmask", "msp", "psp", "control"}
MRS_SPECIAL = {"primask", "basepri", "faultmask"}
ALIASES = {"sp": 13, "lr": 14, "pc": 15, "ip": 12,
           "sb": 9, "sl": 10, "fp": 11}


def regnum(name: str) -> int:
    if name in ALIASES:
        return ALIASES[name]
    return int(name[1:])


def main(argv: list[str]) -> int:
    src = argv[1] if len(argv) > 1 else "payload.bin"
    dst = argv[2] if len(argv) > 2 else "payload_patched.bin"
    image = bytearray(open(src, "rb").read())
    md = capstone.Cs(capstone.CS_ARCH_ARM,
                     capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)

    patched = {"mrs": 0, "msr": 0}
    end = CODE_END if CODE_END is not None else len(image)
    for off in range(0, end - 4, 2):
        head = bytes(image[off:off + 4])
        is_mrs = head[0] == 0xEF and head[1] == 0xF3 and (head[3] & 0xF0) == 0x80
        is_msr = (head[0] & 0xF0) == 0x80 and head[1] == 0xF3 and head[3] == 0x88
        if not (is_mrs or is_msr):
            continue
        insn = next(md.disasm(head, off, count=1), None)
        if insn is None or insn.mnemonic not in ("mrs", "msr"):
            continue
        if insn.mnemonic == "mrs":
            m = re.match(r"((?:r\d+|sp|lr|pc|ip|sb|sl|fp)),\s*(\w+)",
                         insn.op_str)
        else:
            m = re.match(r"(\w+),\s*((?:r\d+|sp|lr|pc|ip|sb|sl|fp))",
                         insn.op_str)
        if m is None:
            print(f"  skip 0x{off:08x}: {insn.mnemonic} {insn.op_str!r}")
            continue
        if insn.mnemonic == "mrs":
            reg, special = m.group(1), m.group(2)
        else:
            special, reg = m.group(1), m.group(2)
        if special not in (MRS_SPECIAL if insn.mnemonic == "mrs"
                           else MSR_SPECIAL):
            continue
        if insn.mnemonic == "mrs":
            rd = regnum(reg)
            if rd < 8:
                image[off:off + 2] = (0x2000 | (rd << 8)).to_bytes(2, "little")
                image[off + 2:off + 4] = b"\x00\xbf"          # nop
            else:
                image[off:off + 4] = bytes([0x4F, 0xF0, 0x00, rd])
        else:
            image[off:off + 4] = b"\x00\xbf\x00\xbf"      # nop; nop
        patched[insn.mnemonic] += 1

    open(dst, "wb").write(image)
    print(f"wrote {dst}: patched {patched['mrs']} mrs, {patched['msr']} msr")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

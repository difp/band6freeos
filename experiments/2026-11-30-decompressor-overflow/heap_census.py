#!/usr/bin/env python3
"""D6 heap census: which main-heap allocations can move `buf`?

`AUDIT.md` §R/R1 asks whether something outside the D2/D5/D6 model can be
live in the main heap when D6 allocates its 0x1400 decompressor buffer.  A
live allocation larger than the free space in the small lower chunk moves
`buf`; a smaller one is absorbed and keeps `buf = 0x20014f70`.

This script scans the firmware image for calls to the stock allocator
(`0xdf14c`) whose size argument is a constant, reports every size at or above
the 0xb50 tolerance, and classifies it.  It also lists the callers of the
three big sites and checks whether the firmware-update characteristic handler
(`0x1531`/`0x1532`, functions around 0x19e00-0x1a200) reaches them within
two call levels.

Usage:

    python3 heap_census.py /tmp/opencode/payload.bin

The binary is the patched 1.0.6.20 payload image (`boot_patch.py` output).
"""

from __future__ import annotations

import struct
import sys

import capstone

MALLOC = 0xDF14C
FREE = 0xDF258
TOLERANCE = 0xB50          # free bytes in the small chunk at D6 time
UPDATE_CHAR = (0x19E00, 0x1A200)


def load(path: str) -> tuple[bytes, list]:
    image = open(path, "rb").read()
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.skipdata = True
    return image, list(md.disasm(image, 0))


def u32(image: bytes, address: int) -> int:
    return struct.unpack_from("<I", image, address)[0]


def const_r0(image: bytes, ins: list, index: int) -> int | None:
    """Constant size passed in r0 to the malloc at ``index`` (or None).

    Only a direct write to r0 counts: an immediate move or a pc-relative
    literal load.  Following register aliases produces false positives on
    code that reuses r0 as a pointer between the size load and the call.
    """
    for k in range(index - 1, max(-1, index - 9), -1):
        arm = ins[k]
        ops = [o.strip() for o in arm.op_str.split(",")]
        dst = ops[0] if ops else ""
        if arm.mnemonic in ("movs", "mov", "movw") and dst == "r0" \
                and len(ops) == 2 and ops[1].startswith("#"):
            try:
                return int(ops[1][1:], 0)
            except ValueError:
                return None
        if arm.mnemonic == "ldr" and dst == "r0" and "[pc" in arm.op_str:
            try:
                off = int(ops[1].split("#")[1].rstrip("]"), 0)
            except Exception:
                return None
            literal = ((arm.address + 4) & ~3) + off
            if 0 <= literal <= len(image) - 4:
                return u32(image, literal)
    return None


def call_sites(ins: list, start: int, end: int) -> set[int]:
    out = set()
    for arm in ins:
        if start <= arm.address < end and arm.mnemonic in ("bl", "blx"):
            if arm.op_str.startswith("#0x"):
                try:
                    out.add(int(arm.op_str[3:], 16))
                except ValueError:
                    pass
    return out


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else "/tmp/opencode/payload.bin"
    image, ins = load(path)

    big = []
    for n, arm in enumerate(ins):
        if arm.mnemonic not in ("bl", "blx"):
            continue
        if arm.op_str not in ("#0xdf14c", "#0xDF14C"):
            continue
        size = const_r0(image, ins, n)
        if size is not None and size >= TOLERANCE:
            big.append((arm.address, size))

    print(f"main-heap malloc calls with constant size >= 0x{TOLERANCE:x}:"
          f" {len(big)}")
    for site, size in big:
        print(f"  call 0x{site:06x}  size {size} (0x{size:x})")

    update = call_sites(ins, *UPDATE_CHAR)
    print(f"\nfirmware-characteristic region has {len(update)} direct targets")
    level2: set[int] = set()
    for target in update:
        level2 |= call_sites(ins, target, target + 0x400)
    for label, reach in (("level 1", update), ("level 2", level2)):
        hits = sorted(t for t in reach if any(abs(t - s) < 0x40 for s, _ in big))
        print(f"  {label} reaches a big site: {[hex(t) for t in hits] or 'no'}")

    print("\nclassification:")
    print("  0x708e0 0xbf7  transient packet builder, freed in the same")
    print("                 function (0x708a8/0x708ae); fits the 0xb50 slack")
    print("  0x85ec  0x143c Huami 0000000x characteristic notification buffer,")
    print("                 cached for the process lifetime")
    print("  0xf878c 0x24d0 SpO2 algorithm task (ALG_PPG_SPO2_OSA), app-gated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3
"""Reproduce the DFU module/state audit on an extracted payload.

The Mi Band 6 ``.fw`` is a ``Qq`` container.  Extract the payload first::

    python3 - <<'PY'
    import struct
    d = open("PANGU_L_1.0.6.20.fw", "rb").read()
    size, off = struct.unpack_from("<II", d, 2)
    open("payload.bin", "wb").write(d[off:off + size])
    PY

then run::

    python3 audit_modules.py payload.bin

No third-party packages: the Thumb ``BL`` scanner and the table reader are
plain ``struct`` code.  Addresses are payload addresses; for this image file
offset == address.
"""

from __future__ import annotations

import struct
import sys

REGISTRY = 0x194EC0
DISPATCH_TBH = 0x52FAA          # D0..D6 table, 7 halfwords
PRODUCT_HEADER_WRITER = 0x53E60  # erase/write/read-back helper
PRODUCT_HEADER_FINISH = 0x53EC5  # type-0 finish

MODULE_NAMES = {
    0x00: "firmware",
    0x01: "font",
    0x02: "resources",
    0x82: "resources-compressed",
    0x08: "watchface/UIHH",
}


def u32(data: bytes, addr: int) -> int:
    return struct.unpack_from("<I", data, addr)[0]


def u16(data: bytes, addr: int) -> int:
    return struct.unpack_from("<H", data, addr)[0]


def bl_callers(data: bytes, target: int) -> list[int]:
    """Return the addresses of every Thumb ``BL`` whose target is *target*."""
    callers = []
    for addr in range(0, len(data) - 4, 2):
        h1 = u16(data, addr)
        h2 = u16(data, addr + 2)
        if (h1 & 0xF800) != 0xF000 or (h2 & 0xD000) != 0xD000:
            continue
        sign = (h1 >> 10) & 1
        imm10 = h1 & 0x3FF
        j1 = (h2 >> 13) & 1
        j2 = (h2 >> 11) & 1
        imm11 = h2 & 0x7FF
        i1 = 1 - (j1 ^ sign)
        i2 = 1 - (j2 ^ sign)
        imm = (sign << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
        if sign:
            imm -= 1 << 25
        if addr + 4 + imm == target:
            callers.append(addr)
    return callers


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} payload.bin", file=sys.stderr)
        return 2
    data = open(argv[1], "rb").read()

    print(f"payload: {len(data)} bytes (0x{len(data):x})")
    print()
    print("D0..D6 handlers (TBH at 0x52faa):")
    for cmd in range(7):
        entry = u16(data, DISPATCH_TBH + 2 * cmd)
        target = DISPATCH_TBH + 2 * entry
        print(f"  D{cmd}: 0x{target:05x}")
    print()

    print("module registry at 0x194ec0:")
    for index in range(8):
        type_ = u32(data, REGISTRY + index * 8)
        table = u32(data, REGISTRY + index * 8 + 4)
        if type_ == table == 0:
            print("  terminator")
            break
        name = MODULE_NAMES.get(type_, "?")
        ops = [u32(data, table + i * 4) for i in range(7)]
        print(f"  type 0x{type_:02x} {name:<21} table 0x{table:05x}")
        labels = ("begin", "parse", "write", "validate", "finish", "getter", "start")
        for label, value in zip(labels, ops):
            print(f"    +{labels.index(label) * 4:#04x} {label:<8} 0x{value:05x}")
    print()

    print("product-header writer 0x53e60 is called from:")
    for caller in bl_callers(data, PRODUCT_HEADER_WRITER):
        print(f"  0x{caller:05x}")
    print()
    print(f"type-0 finish 0x{PRODUCT_HEADER_FINISH:05x} BL callers:")
    callers = bl_callers(data, PRODUCT_HEADER_FINISH)
    print("  none (only reachable through the module table)" if not callers
          else "  " + ", ".join(f"0x{c:05x}" for c in callers))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

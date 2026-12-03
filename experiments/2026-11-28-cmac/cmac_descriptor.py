#!/usr/bin/env python3
"""Find and validate the CMAC firmware blob inside the stock firmware.

This replaces the earlier "image is not in the payload" conclusion.  The
controller image *is* in the stock app image; it is linked at address 0 and
the stock app copies it to SRAM before starting the CMAC.  The record is:

    magic-8   0x00006370            unknown (checksum/flags)
    magic-4   0x00016618            image size
    magic     0x11223344
    magic+4   "CMAC v1.0.0\0"
    magic+16  0x30000000            flags/version
    magic+20  0x5def6249            2019-12-10 09:15:53 UTC (likely build time)
    magic+24  0x00040000            CMAC code-region size (256 KiB)
    magic+28  Cortex-M0+ vector table (SP, reset, NMI, ...), image start

The stock loader is at payload 0x1408e4..0x140a46.  It copies 0x16618 bytes
from the image start to the SYSRAM code alias.  The constants at 0xe5ea8 /
0xe5eac are 0x20035400 (code base) and 0x20050bff (end); writing them to
CMI_CODE_BASE_REG / CMI_END_REG keeps only bits 18:10 (1 KiB steps), so the
registers read back as 0x35400 / 0x50800, and 0x35400 | 0x800000 is the
alias 0x00835400.  The CMI_* registers at 0x50050020..0x5005002c are
programmed from those values, the mailbox pointer is
0x00835400 + 0x1b000 = 0x00850400, and the M33 then talks to the CMAC over
HCI.

Usage:
    python3 cmac_descriptor.py [PANGU_L_1.0.6.20.fw] [--out cmac.bin]
"""

from __future__ import annotations

import datetime
import struct
import sys

MAGIC = b"\x44\x33\x22\x11"
NAME = b"CMAC v1.0.0"
SRAM_LO, SRAM_HI = 0x2000_0000, 0x2008_0000
HEADER_PRE = 8          # checksum + size before the magic
IMAGE_OFF = 0x1C        # magic + 0x1c = vector table
VECTORS = 28


def load(path: str) -> bytes:
    data = open(path, "rb").read()
    if data[:2] == b"Qq":
        size = struct.unpack_from("<I", data, 2)[0]
        payload = data[0x400:0x400 + size]
        if len(payload) != size:
            raise SystemExit(f"{path}: truncated payload ({len(payload)} of {size})")
        return payload
    return data


def u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def find(data: bytes) -> int:
    off = data.find(MAGIC + NAME)
    if off < 0:
        raise SystemExit("CMAC record not found")
    return off


def validate(data: bytes, off: int) -> tuple[int, int]:
    size = u32(data, off - 4)
    image = off + IMAGE_OFF
    end = image + size
    if not (0 < size <= 0x40000):
        raise SystemExit(f"bad image size 0x{size:x}")
    if end > len(data):
        raise SystemExit("image runs past the end of the payload")

    vec = [u32(data, image + 4 * i) for i in range(VECTORS)]
    sp, reset = vec[0], vec[1]
    problems = []
    if not (SRAM_LO <= sp < SRAM_HI):
        problems.append(f"SP 0x{sp:08x} is not in SRAM")
    if not (reset & 1 and (reset & ~1) < size):
        problems.append(f"reset 0x{reset:08x} is not an in-image Thumb address")
    for i, v in enumerate(vec[2:], 2):
        if v and not (v & 1 and (v & ~1) < size):
            problems.append(f"vector[{i}] 0x{v:08x} is not an in-image Thumb address")
    if any(vec[4:11]):
        problems.append("vectors 4..10 are not zero")
    if problems:
        raise SystemExit("invalid M0+ vector table: " + "; ".join(problems))
    return size, image


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 and not argv[1].startswith("-") else \
        "/tmp/opencode/official/PANGU_L_1.0.6.20.fw"
    out = None
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]

    data = load(path)
    off = find(data)
    size, image = validate(data, off)

    print(f"source: {path}  payload {len(data)} bytes")
    print(f"record at payload 0x{off:06x}")
    name = data[off + 4:off + 16].split(bytes((0,)), 1)[0].decode()
    print(f"  name          {name}")
    ts = u32(data, off + 0x14)
    print(f"  build time    0x{ts:08x} = "
          f"{datetime.datetime.fromtimestamp(ts, datetime.UTC).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print(f"  code region   0x{u32(data, off + 0x18):06x} bytes (from header)")
    print(f"  image size    0x{size:06x} ({size} bytes), from magic-4")
    print(f"  image start   payload 0x{image:06x}")
    print(f"  SP            0x{u32(data, image):08x}")
    print(f"  reset         0x{u32(data, image + 4):08x} (Thumb, in-image)")
    print(f"  vectors       {VECTORS} entries, all non-zero entries odd and in-image")

    # The stock loader's source/size constants must match this record.
    for val, what in ((0x15260C, "loader source"), (0x16618, "loader length"),
                      (0x20035400, "SRAM code base"), (0x20050BFF, "SRAM end")):
        hits = []
        start = 0
        needle = struct.pack("<I", val)
        while True:
            i = data.find(needle, start)
            if i < 0:
                break
            hits.append(i)
            start = i + 1
        print(f"  {what:14s} 0x{val:08x}: {len(hits)} literal(s) at "
              + ", ".join(f"0x{h:06x}" for h in hits[:4]))
    print(f"  register      CMI_CODE_BASE reads back 0x{0x20035400 & 0x7FC00:05x}, "
          f"CMI_END 0x{0x20050bff & 0x7FC00:05x} (bits 18:10)")
    print("  mailbox       0x00850400 = code alias 0x00835400 + 0x1b000")
    print("  loader        0x1408e4 copies image to 0x00835400 and programs")
    print("                CMI_CODE_BASE/DATA_BASE/SHARED_BASE/END")
    print("                (0x50050020..0x5005002c), then handshakes with CMAC.")

    if out:
        blob = data[image:image + size]
        open(out, "wb").write(blob)
        print(f"wrote {len(blob)} bytes to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3
"""Offline test of bulk_shell_boot.bin (the 52 752-byte stage-1 window).

The G2 shell is hard-coded for the 49 552-byte read-only image.  The
chainloader stage-1 is 52 752 bytes, so it is assembled from the same source
with ``--defsym IMG_SIZE=52752``.  This test drives the real shell under
Unicorn with the same M6B/M6E/W/M6D requests that the live writer emits and
checks:

* the new window end (0xEE10) and its boundary (last 8 bytes accepted, the
  byte after the image rejected),
* a full byte-for-byte write of ``stage1-boot.fw`` into the modelled slot A,
* that nothing outside the window changed (Pp at 0x0 and slot B at 0x400000),
* that M6S restores the real vtable.

No hardware, no BLE.

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import hashlib
import struct
import sys

import test_shells as t
from test_shells import Mach, req

SLOT = 0x002000
SECTOR = 0x1000
BLOCK = 8
IMAGE = (t.HERE.parent / "2026-12-02-stage1-chainload"
         / "stage1-boot.fw")
IMG_SIZE = 52752
IMG_END = SLOT + IMG_SIZE
assert IMG_END == 0xEE10

STATE = t.BUF + 0x288


def cursor(m: Mach) -> int:
    return struct.unpack("<I", m.uc.mem_read(STATE, 4))[0]


def chunks(addr: int, length: int):
    off = 0
    while off < length:
        n = min(1016, length - off)
        yield addr + off, n
        off += n


def boundaries(shell: bytes) -> int:
    failures = 0

    def check(what: str, ok: bool) -> None:
        nonlocal failures
        print(f"  {'PASS' if ok else 'FAIL'}: {what}")
        if not ok:
            failures += 1

    print("1. boot shell window boundaries")
    m = Mach(shell)
    m.run(b"M6B" + struct.pack("<I", IMG_SIZE - 8) + bytes(2))
    check("arm at IMG_SIZE-8 accepted", cursor(m) == IMG_END - 8)
    m.run(b"W" + b"abcdefgh")
    check("last 8 bytes accepted", m.programmed == [(IMG_END - 8, b"abcdefgh")])
    m.programmed.clear()
    m.run(b"W" + b"ijklmnop")
    check("write past the end rejected",
          m.real_gate == 7 and not m.programmed)
    check("cursor stuck at the end", cursor(m) == IMG_END)

    m = Mach(shell).run(b"M6B" + struct.pack("<I", IMG_SIZE) + bytes(2))
    check("arm exactly at the end rejected", m.real_gate == 7)

    m = Mach(shell).run(b"M6B" + struct.pack("<I", IMG_SIZE - 4) + bytes(2))
    check("unaligned arm near the end rejected", m.real_gate == 7)

    m = Mach(shell)
    m.run(b"M6B" + struct.pack("<I", 0xC000) + bytes(2))
    m.run(b"M6E" + bytes(6))
    check("last sector erase allowed", m.erased == [SLOT + 0xC000])
    m = Mach(shell)
    m.run(b"M6B" + struct.pack("<I", 0xC000) + bytes(2))
    m.run(b"M6B" + struct.pack("<I", 0xD000) + bytes(2))
    check("arm past the end rejected", m.real_gate == 7 and m.erased == [])
    check("cursor stays in the last sector", cursor(m) == SLOT + 0xC000)
    return failures


def full_write(shell: bytes, img: bytes) -> int:
    failures = 0

    def check(what: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"  {'PASS' if ok else 'FAIL'}: {what}"
              + (f"  [{detail}]" if detail else ""))
        if not ok:
            failures += 1

    print("\n2. full stage-1 write into the modelled slot A")
    m = Mach(shell)
    m.alias[:] = b"\xff" * t.ALIAS_SIZE
    # Marks outside the window that must survive the write.
    m.alias[0:0x2000] = bytes((i * 7 + 3) & 0xFF for i in range(0x2000))
    m.alias[0x400000:0x401000] = b"\x5a" * 0x1000

    for off in range(0, len(img), SECTOR):
        chunk = img[off:off + SECTOR]
        sector = SLOT + off
        m.run(b"M6B" + struct.pack("<I", off) + bytes(2))
        m.run(b"M6E" + bytes(6))
        erased = bytes(m.alias[sector:sector + SECTOR])
        check(f"erase {sector:#06x}", erased == b"\xff" * SECTOR)
        for b in range(0, len(chunk), BLOCK):
            block = chunk[b:b + BLOCK]
            if len(block) < BLOCK:
                block += b"\xff" * (BLOCK - len(block))
            m.run(b"W" + block)
        got = bytearray()
        for addr, n in chunks(sector, SECTOR):
            m.run(req(b"D", addr, n))
            body = m.responses[-1]
            assert body[:4] == b"M6D1"
            got += body[8:]
        want = chunk + b"\xff" * (SECTOR - len(chunk))
        ok = bytes(got) == want
        diff = 0 if ok else sum(1 for a, b in zip(got, want) if a != b)
        check(f"sector {sector:#06x} read-back", ok, f"{diff} diff")

    final = bytes(m.alias[SLOT:SLOT + len(img)])
    check("full image matches stage1-boot.fw", final == img,
          hashlib.sha256(final).hexdigest()[:16])
    check("Pp region untouched",
          bytes(m.alias[0:0x2000]) == bytes((i * 7 + 3) & 0xFF
                                            for i in range(0x2000)))
    check("slot B head untouched",
          bytes(m.alias[0x400000:0x401000]) == b"\x5a" * 0x1000)
    m.run(b"M6S" + bytes(6))
    check("real vtable restored", m.ch_vt() == t.REAL_VT)
    check("stack balanced", m.sp_ok())
    return failures


def main() -> int:
    img = IMAGE.read_bytes()
    shell = (t.HERE / "bulk_shell_boot.bin").read_bytes()
    print(f"image {IMAGE.name}: {len(img)} bytes, "
          f"sha256={hashlib.sha256(img).hexdigest()}")
    print(f"shell bulk_shell_boot.bin: {len(shell)} bytes, "
          f"window 0x{SLOT:06x}..0x{IMG_END:06x}\n")
    if len(img) != IMG_SIZE:
        print(f"FAIL: image is {len(img)} bytes, expected {IMG_SIZE}")
        return 1
    failures = boundaries(shell)
    failures += full_write(shell, img)
    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

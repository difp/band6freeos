#!/usr/bin/env python3
"""Offline end-to-end simulation of the G2 request sequence.

Drives the real ``bulk_shell.bin`` under Unicorn with the same commands that
``g2_write.py`` emits (M6B, M6E, W, M6D), over a 4 MiB aliased-flash model,
and checks that the modelled slot A ends up byte-identical to the .fw file.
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
IMAGE = t.HERE.parent / "2026-12-02-stage1-image" / "stage1-readonly-failsafe.fw"


def chunks(addr, length):
    off = 0
    while off < length:
        n = min(1016, length - off)
        yield addr + off, n
        off += n


def main():
    img = IMAGE.read_bytes()
    shell = (t.HERE / "bulk_shell.bin").read_bytes()
    m = Mach(shell)
    m.alias[:] = b"\xff" * t.ALIAS_SIZE

    for off in range(0, len(img), SECTOR):
        chunk = img[off:off + SECTOR]
        sector = SLOT + off
        m.run(b"M6B" + struct.pack("<I", off) + bytes(2))
        m.run(b"M6E" + bytes(6))
        erased = bytes(m.alias[sector:sector + SECTOR])
        assert erased == b"\xff" * SECTOR, f"erase {sector:#x}"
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
        if bytes(got) != want:
            diff = sum(1 for a, b in zip(got, want) if a != b)
            print(f"FAIL: sector {sector:#x} differs in {diff} byte(s)")
            return 1
        print(f"  PASS: sector {sector:#x} ({len(chunk)} bytes)")

    final = bytes(m.alias[SLOT:SLOT + len(img)])
    ok = final == img
    print(f"\n{'PASS' if ok else 'FAIL'}: full image "
          f"sha256={hashlib.sha256(final).hexdigest()[:16]}")
    m.run(b"M6S" + bytes(6))
    assert m.ch_vt() == t.REAL_VT
    print("PASS: real vtable restored")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

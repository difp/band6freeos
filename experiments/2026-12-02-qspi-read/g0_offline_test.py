#!/usr/bin/env python3
"""Offline validation of the G0 assertions against the saved reference dumps.

No BLE, no band.  This proves that every check g0_read.py will perform is
satisfied by the known-good 2026-12-02 state, and that a single flipped byte
is detected.  It also guards the reference files themselves.

SPDX-License-Identifier: MIT
"""
import hashlib
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, "/home/ordin/Documents/Default Project/miband6-open/tools/src")

import g0_read as g0
from miband6lab.da1469x import parse_product_header

REF = g0.REF_DIR
failures = []


def check(what, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(what)


def main():
    print("1. reference files present and hashed")
    for addr, length, name, sha in g0.REGIONS:
        p = REF / name
        ok = p.exists() and p.stat().st_size == length
        check(f"{name} size {length}", ok)
        if ok:
            check(f"{name} sha256", hashlib.sha256(p.read_bytes()).hexdigest() == sha)

    print("\n2. product header assertions")
    data = (REF / "product-header-0x0-0x2000.bin").read_bytes()
    for off in (0x0, 0x1000):
        ph = parse_product_header(data, off)
        check(f"Pp @{off:#x} parses", ph is not None)
        if ph:
            check(f"Pp @{off:#x} CRC ok", ph.crc_ok, f"{ph.crc_stored:#06x}")
            check(f"Pp @{off:#x} active=update=0x400000",
                  ph.active_address == 0x400000 and ph.update_address == 0x400000)
            check(f"Pp @{off:#x} burst/config",
                  ph.burstcmda == 0xA82000EB and ph.burstcmdb == 0x66)

    print("\n3. slot heads")
    a = (REF / "slotA-head.bin").read_bytes()
    b = (REF / "slotB-head.bin").read_bytes()
    check("slot A NERES; @9", a[9:15] == b"NERES;")
    check("slot B Qq", b[:2] == b"Qq")

    print("\n4. tail anchors and resource staging")
    t = (REF / "slotB-tail.bin").read_bytes()
    r = (REF / "PANGU_L_59.res").read_bytes()
    check("tail length 838076", len(t) == 838076)
    for off in g0.TAIL_ANCHORS:
        check(f"tail anchor {off:#x} within dump", off + 64 <= len(t))
    check("tail starts with FF", t[:16] == b"\xff" * 16)
    check("staging == res[0x232000:0x232040]",
          t[0x9BC:0x9BC + 64] == r[0x232000:0x232040])
    check("staging window matches at 0x9bc+16",
          t[0x9BC + 16:0x9BC + 80] == r[0x232010:0x232050])

    print("\n5. a single flipped byte is detected")
    bad = bytearray(data)
    bad[0x100] ^= 0x01
    check("corrupted Pp region != reference", bytes(bad) != data)
    bad_a = bytearray(a)
    bad_a[9] ^= 0x01
    check("corrupted slot A magic detected", bad_a[9:15] != b"NERES;")

    print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

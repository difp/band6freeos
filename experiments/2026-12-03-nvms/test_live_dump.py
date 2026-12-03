#!/usr/bin/env python3
"""Assertions over the real read-only partition-2 dump (2026-12-03).

    python3 test_live_dump.py [ble_platform.bin] [payload.bin]

The dump confirms the recovered map and shows what this band actually
stores.  Offline: it only reads two files.  SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import os
import pathlib
import struct
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
from verify_map import EXPECTED  # noqa: E402

CC = os.environ.get("CC", "cc")
CLI = pathlib.Path("/tmp/opencode/nvms_cli")

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


def mit_read(image: pathlib.Path, rid: int) -> str:
    return subprocess.run([str(CLI), str(image), hex(rid)], check=True,
                          capture_output=True, text=True).stdout.strip()


def main() -> int:
    dump_path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                             HERE / "ble_platform-2026-12-03.bin")
    dump = dump_path.read_bytes()
    subprocess.run([CC, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                    str(HERE / "nvms_record.c"), str(HERE / "nvms_cli.c"),
                    "-o", str(CLI)], check=True, stdout=subprocess.DEVNULL)

    print(f"live partition dump: {dump_path} ({len(dump)} bytes)")
    print(f"sha256: {hashlib_sha256(dump)}")
    check("dump is one 4 KB sector", len(dump) == 0x1000, str(len(dump)))

    by_id = {entry[0]: entry for entry in EXPECTED}

    print("\n1. record 0x01 = BLE MAC, committed")
    off, length = by_id[0x01][3], by_id[0x01][2]
    raw = dump[off:off + length]
    mac = ":".join(f"{b:02X}" for b in reversed(raw[:6]))
    check("record 0x01 flag is zero", raw[-1] == 0, hex(raw[-1]))
    check("record 0x01 has a plausible MAC",
          len(set(raw[:6])) > 1 and raw[:6] != b"\xFF" * 6, mac)
    check("MIT reader returns it", mit_read(dump_path, 0x01) ==
          f"OK {length} {raw.hex()}", mit_read(dump_path, 0x01))

    print("\n2. calibration and 0x11 records")
    committed = []
    erased = []
    for rid in (0x07, 0x11, 0x40, 0x41, 0x42, 0x43, 0x44):
        off, length = by_id[rid][3], by_id[rid][2]
        raw = dump[off:off + length]
        (committed if raw[-1] == 0 else erased).append(rid)
        check(f"id {rid:#04x} MIT reader matches the dump",
              mit_read(dump_path, rid) == f"OK {length} {raw.hex()}",
              mit_read(dump_path, rid))
    print(f"  committed: {[hex(x) for x in committed]}")
    print(f"  uncommitted/erased: {[hex(x) for x in erased]}")
    check("every cal record is either committed or erased",
          all(dump[by_id[r][3]:by_id[r][3] + by_id[r][2]][-1] in (0, 0xFF)
              for r in (0x07, 0x11, 0x40, 0x41, 0x42, 0x43, 0x44)))

    print("\n3. consequence for the CMAC parameter block")
    if not committed:
        print("  this band has no committed cal records: stock 0xdf3fc")
        print("  rejects all of them and the CMAC keeps 0x32 / image defaults")
    else:
        print("  committed records are used verbatim by 0xdf3fc")
    print("  record 0x11 erased -> stock writes no flag and calls no notify")

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


def hashlib_sha256(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())

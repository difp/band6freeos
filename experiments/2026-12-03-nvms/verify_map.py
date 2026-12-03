#!/usr/bin/env python3
"""Verify the MIT record map against the official 1.0.6.20 payload.

    python3 verify_map.py [/tmp/opencode/payload.bin] [partition2.bin]

Without a partition dump this checks only the static table and the NVMS
partition entry.  With a 4 KB dump of 0x1FFF000 it also prints each record
and whether its commit flag is zero.  Read-only; nothing is written.
SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import pathlib
import struct
import sys

MAP_OFF = 0x217B94
OBJ_OFF = 0x217BDC
NVMS_TABLE = 0x217AD8
PART_ID = 0x02

EXPECTED = [
    (0x01, 0, 7, 0x00),
    (0x07, 0, 3, 0x07),
    (0x11, 0, 2, 0x13),
    (0x40, 0, 3, 0x17),
    (0x41, 0, 2, 0x1A),
    (0x42, 0, 2, 0x1C),
    (0x43, 0, 3, 0x1E),
    (0x44, 0, 3, 0x21),
    (0x80, 0, 17, 0x24),
]


def main() -> int:
    payload_path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                                "/tmp/opencode/payload.bin")
    dump_path = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else None
    payload = payload_path.read_bytes()
    failures = 0

    def check(what: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"  {'PASS' if ok else 'FAIL'}: {what}"
              + (f"  [{detail}]" if detail else ""))
        failures += 0 if ok else 1

    name_ptr, part_id, _reserved, map_ptr, count, _fn = \
        struct.unpack_from("<IIIIII", payload, OBJ_OFF)
    name = payload[name_ptr:payload.index(b"\0", name_ptr)].decode()
    print("1. ble_platform object")
    check("object name", name == "ble_platform", name)
    check("NVMS id", part_id == PART_ID, hex(part_id))
    check("map pointer", map_ptr == MAP_OFF, hex(map_ptr))
    check("map count", count == len(EXPECTED), str(count))

    print("\n2. record map")
    for i, expect in enumerate(EXPECTED):
        e = struct.unpack_from("<BBHI", payload, map_ptr + i * 8)
        check(f"entry {i} id={expect[0]:#04x}", e == expect,
              f"got {e[0]:#04x}/{e[1]}/{e[2]}/{e[3]:#x}")

    print("\n3. NVMS partition entry")
    start = size = None
    for i in range(14):
        s, sz, pid, _flags = struct.unpack_from("<HHBB", payload,
                                                NVMS_TABLE + i * 6)
        if pid == PART_ID:
            start, size = s, sz
    check("partition 2 present", start is not None)
    if start is not None:
        check("partition 2 base", start * 0x1000 == 0x1FFF000, hex(start))
        check("partition 2 size", size * 0x1000 == 0x1000, hex(size))

    if dump_path is not None:
        dump = dump_path.read_bytes()
        print(f"\n4. records in {dump_path} ({len(dump)} bytes)")
        check("dump size", len(dump) == 0x1000, str(len(dump)))
        for record_id, _flags, length, off in EXPECTED:
            if off + length > len(dump):
                check(f"record {record_id:#04x} in range", False)
                continue
            raw = dump[off:off + length]
            flag = raw[-1]
            print(f"  id {record_id:#04x} off {off:#04x} len {length}: "
                  f"{raw.hex(' ')}  flag={flag:#04x}"
                  f"{' (committed)' if flag == 0 else ' (uncommitted)'}")

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

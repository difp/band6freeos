#!/usr/bin/env python3
"""Build and verify the slot-A image for the stage-1 chainloader.

The image that would be written to the custom slot is a plain 0x2FE000-byte
blob starting at A+0x00000 (absolute 0x2000):

    +0x00000 .. +0x1FFFF   stage-1 chainloader (Qq image, 128 KiB window)
    +0x20000 .. +0x2FBFFF  OS image (Qq, payload at +0x400)
    +0x2FC000 .. +0x2FDFFF  boot counter B (erased)
    +0x2FE000 .. +0x2FFFFF  boot counter A (erased)

`build` combines the two Qq images and checks every layout invariant.
`verify` re-checks a previously built blob.  Neither touches hardware.

Usage:
    slot_image.py build  --stage1 stage1-boot.fw --os os.fw -o slot-a.bin
    slot_image.py verify slot-a.bin
    slot_image.py extract --os slot-a.bin -o os.fw
SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import struct
import sys
import zlib

SLOT_BASE = 0x2000
SLOT_SIZE = 0x2FE000
STAGE1_WINDOW = 0x20000
OS_OFFSET = 0x20000
QQ_PAYLOAD = 0x400
SECTOR = 0x1000
COUNTER_B = SLOT_SIZE - 2 * SECTOR
COUNTER_A = SLOT_SIZE - SECTOR
OS_MAX = COUNTER_B - OS_OFFSET

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


def inspect_qq(blob: bytes, base: int, where: str) -> tuple[int, int]:
    """Validate an embedded Qq image and return (payload_size, crc)."""
    if base + 0x10 > len(blob):
        raise ValueError(f"{where}: truncated Qq header")
    if blob[base:base + 2] != b"Qq":
        raise ValueError(f"{where}: missing Qq magic")
    size, crc = struct.unpack_from("<II", blob, base + 2)
    payload_at = base + QQ_PAYLOAD
    if size == 0:
        raise ValueError(f"{where}: zero payload")
    if payload_at + size > len(blob):
        raise ValueError(f"{where}: payload runs past the blob")
    actual = zlib.crc32(blob[payload_at:payload_at + size]) & 0xFFFFFFFF
    if actual != crc:
        raise ValueError(
            f"{where}: payload CRC {actual:#010x} != header {crc:#010x}")
    return size, crc


def load_qq(path: pathlib.Path, label: str) -> bytes:
    data = path.read_bytes()
    if len(data) < QQ_PAYLOAD + 8:
        raise SystemExit(f"{label}: {path} is too small")
    size, _ = inspect_qq(data, 0, label)
    if len(data) != QQ_PAYLOAD + size:
        raise SystemExit(
            f"{label}: {path} has {len(data)} bytes, header says "
            f"{QQ_PAYLOAD + size}")
    return data


def cmd_build(args: argparse.Namespace) -> int:
    stage1 = load_qq(pathlib.Path(args.stage1), "stage-1")
    os_image = load_qq(pathlib.Path(args.os), "OS")

    print("slot-A image layout")
    check("stage-1 fits its 128 KiB window", len(stage1) <= STAGE1_WINDOW,
          f"{len(stage1)} <= {STAGE1_WINDOW}")
    check("OS starts at +0x20000", OS_OFFSET == STAGE1_WINDOW)
    check("OS fits before the counters", len(os_image) <= OS_MAX,
          f"{len(os_image)} <= {OS_MAX}")

    blob = bytearray(b"\xFF" * SLOT_SIZE)
    blob[0:len(stage1)] = stage1
    blob[OS_OFFSET:OS_OFFSET + len(os_image)] = os_image

    out = pathlib.Path(args.output)
    out.write_bytes(blob)
    print(f"\nwrote {out}: {len(blob)} bytes")
    print(f"sha256 {hashlib.sha256(blob).hexdigest()}")

    return 0 if cmd_verify_path(out) == 0 and failures == 0 else 1


def cmd_verify_path(path: pathlib.Path) -> int:
    blob = path.read_bytes()
    print(f"\nverify {path}")
    check("slot size", len(blob) == SLOT_SIZE,
          f"{len(blob)} == {SLOT_SIZE}")

    try:
        stage1_size, _ = inspect_qq(blob, 0, "stage-1")
        check("stage-1 Qq valid", True, f"payload {stage1_size}")
    except ValueError as exc:
        check("stage-1 Qq valid", False, str(exc))
        stage1_size = 0

    check("stage-1 inside its window", stage1_size <= STAGE1_WINDOW,
          f"{stage1_size} <= {STAGE1_WINDOW}")

    try:
        os_size, _ = inspect_qq(blob, OS_OFFSET, "OS")
        check("OS Qq valid", True, f"payload {os_size}")
    except ValueError as exc:
        check("OS Qq valid", False, str(exc))
        os_size = 0

    end = OS_OFFSET + QQ_PAYLOAD + os_size
    check("OS ends before the counters", end <= COUNTER_B,
          f"{end:#x} <= {COUNTER_B:#x}")
    check("OS does not overlap stage-1",
          OS_OFFSET >= stage1_size,
          f"{OS_OFFSET:#x} >= {stage1_size:#x}")

    counter_area = blob[COUNTER_B:]
    check("counter sectors erased", counter_area == b"\xFF" * (2 * SECTOR),
          f"{len(counter_area)} bytes")

    sp, reset = struct.unpack_from("<II", blob, OS_OFFSET + QQ_PAYLOAD)
    check("OS initial SP in SRAM", 0x20000000 <= sp < 0x20080000, hex(sp))
    check("OS initial SP outside CMAC RAM",
          not (0x20035400 <= sp < 0x20035400 + 0x16618), hex(sp))
    check("OS reset is Thumb", reset & 1 == 1, hex(reset))
    payload_alias = 0x16000000 + SLOT_BASE + OS_OFFSET + QQ_PAYLOAD
    check("OS reset inside its payload",
          payload_alias <= reset < payload_alias + os_size, hex(reset))

    return 0 if failures == 0 else 1


def cmd_extract(args: argparse.Namespace) -> int:
    blob = pathlib.Path(args.os).read_bytes()
    if len(blob) != SLOT_SIZE:
        raise SystemExit(f"expected {SLOT_SIZE} bytes, got {len(blob)}")
    size, _ = inspect_qq(blob, OS_OFFSET, "OS")
    out = pathlib.Path(args.output)
    out.write_bytes(blob[OS_OFFSET:OS_OFFSET + QQ_PAYLOAD + size])
    print(f"wrote {out}: {QQ_PAYLOAD + size} bytes")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="combine stage-1 and OS")
    build.add_argument("--stage1", required=True)
    build.add_argument("--os", required=True)
    build.add_argument("-o", "--output", required=True)
    build.set_defaults(func=cmd_build)

    verify = sub.add_parser("verify", help="check a combined slot image")
    verify.add_argument("image")
    verify.set_defaults(func=lambda a: cmd_verify_path(pathlib.Path(a.image)))

    extract = sub.add_parser("extract", help="pull the OS Qq image out")
    extract.add_argument("--os", required=True)
    extract.add_argument("-o", "--output", required=True)
    extract.set_defaults(func=cmd_extract)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

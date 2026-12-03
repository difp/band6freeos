#!/usr/bin/env python3
"""Negative and round-trip tests for slot_image.py.

Builds the real slot-A layout from the built stage-1 image and the C OS,
then checks that corrupt or oversized inputs are rejected.  Nothing here
touches hardware.

Usage: test_slot_image.py <stage1-boot.fw> <os.fw>
SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import pathlib
import struct
import subprocess
import sys
import zlib

HERE = pathlib.Path(__file__).parent
WORK = pathlib.Path("/tmp/opencode/slot-image-test")
SLOT_SIZE = 0x2FE000
OS_OFFSET = 0x20000
QQ_PAYLOAD = 0x400
SLOT_BASE = 0x2000
ALIAS = 0x16000000

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(HERE / "slot_image.py"),
                           *args], capture_output=True, text=True)


def make_qq(payload: bytes) -> bytes:
    header = b"Qq" + struct.pack("<II", len(payload),
                                  zlib.crc32(payload) & 0xFFFFFFFF)
    return header + b"\x00" * (QQ_PAYLOAD - len(header)) + payload


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    WORK.mkdir(parents=True, exist_ok=True)
    stage1 = pathlib.Path(sys.argv[1])
    os_fw = pathlib.Path(sys.argv[2])

    print("slot image builder\n")
    good = WORK / "slot-a.bin"
    result = run("build", "--stage1", str(stage1), "--os", str(os_fw),
                 "-o", str(good))
    check("valid layout builds", result.returncode == 0,
          result.stderr.strip()[-120:])
    check("valid layout verifies", run("verify", str(good)).returncode == 0)
    check("output is slot sized", good.stat().st_size == SLOT_SIZE,
          str(good.stat().st_size))

    print("\nextract round-trip")
    extracted = WORK / "os_extracted.fw"
    result = run("extract", "--os", str(good), "-o", str(extracted))
    check("extract runs", result.returncode == 0)
    check("extracted image matches", extracted.read_bytes() ==
          os_fw.read_bytes())

    print("\ncorrupt OS payload")
    blob = bytearray(good.read_bytes())
    blob[OS_OFFSET + QQ_PAYLOAD + 0x40] ^= 0xFF
    bad_crc = WORK / "bad-os-crc.bin"
    bad_crc.write_bytes(blob)
    result = run("verify", str(bad_crc))
    check("CRC mismatch rejected", result.returncode != 0 and
          "CRC" in result.stdout)

    print("\ncorrupt stage-1 magic")
    blob = bytearray(good.read_bytes())
    blob[0:2] = b"XX"
    bad_magic = WORK / "bad-stage1.bin"
    bad_magic.write_bytes(blob)
    result = run("verify", str(bad_magic))
    check("bad Qq magic rejected", result.returncode != 0 and
          "magic" in result.stdout)

    print("\ndirty counter sector")
    blob = bytearray(good.read_bytes())
    blob[-1] = 0x00
    dirty = WORK / "dirty-counter.bin"
    dirty.write_bytes(blob)
    result = run("verify", str(dirty))
    check("non-erased counter rejected", result.returncode != 0 and
          "counter" in result.stdout)

    print("\nwrong slot size")
    short = WORK / "short.bin"
    short.write_bytes(good.read_bytes()[:-1])
    result = run("verify", str(short))
    check("truncated slot rejected", result.returncode != 0)

    print("\noversized OS")
    huge = WORK / "huge-os.fw"
    huge.write_bytes(make_qq(b"\x00" * (SLOT_SIZE - OS_OFFSET)))
    result = run("build", "--stage1", str(stage1), "--os", str(huge),
                 "-o", str(WORK / "huge.bin"))
    check("oversized OS rejected", result.returncode != 0 and
          "fits before the counters" in result.stdout)

    print("\nstage-1 overflow")
    big_stage1 = WORK / "big-stage1.fw"
    big_stage1.write_bytes(make_qq(b"\x00" * 0x20001))
    result = run("build", "--stage1", str(big_stage1), "--os", str(os_fw),
                 "-o", str(WORK / "big.bin"))
    check("stage-1 over 128 KiB rejected", result.returncode != 0 and
          "128 KiB" in result.stdout)

    print("\nOS reset points outside its payload")
    blob = bytearray(good.read_bytes())
    size = struct.unpack_from("<I", blob, OS_OFFSET + 2)[0]
    struct.pack_into("<I", blob, OS_OFFSET + QQ_PAYLOAD + 4,
                     ALIAS + SLOT_BASE + OS_OFFSET + QQ_PAYLOAD + size + 8 + 1)
    bad_reset = WORK / "bad-reset.bin"
    bad_reset.write_bytes(blob)
    result = run("verify", str(bad_reset))
    check("out-of-payload reset rejected", result.returncode != 0 and
          "inside its payload" in result.stdout)

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

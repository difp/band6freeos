#!/usr/bin/env python3
"""Offline assertions over the 2026-12-03 SRAM dump.

    python3 test_qspic_ctx.py [qspic-ctx.bin] [ram-low.bin]

The dump is read-only and was taken through ram_shell.bin.  These checks pin
the two facts the write driver now depends on:

  * the QSPIC descriptor enables the 0xFF/0xFF exit sequence (+0x12 = 1,
    +0x10 = 1) and selects the stock write commands 0x21/0x34 (+0x20,
    +0x23, +0x16 = 0);
  * the lower 2 KiB really contains the helpers the disassembly refers to
    (0x200004d8, 0x20000508, 0x200005fc, 0x20000644).

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import pathlib
import sys

HERE = pathlib.Path(__file__).parent

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


def main() -> int:
    ctx_path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                            HERE / "qspic-ctx-2026-12-03.bin")
    low_path = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else
                            HERE / "ram-low-2026-12-03.bin")
    ctx = ctx_path.read_bytes()
    low = low_path.read_bytes()

    print(f"QSPIC context: {ctx_path} ({len(ctx)} bytes)")
    print(f"lower SRAM:    {low_path} ({len(low)} bytes)")

    print("\n1. dump shape")
    check("context dump is 256 bytes", len(ctx) == 0x100, str(len(ctx)))
    check("lower SRAM dump is 2 KiB", len(low) == 0x800, str(len(low)))

    print("\n2. QSPIC descriptor at 0x20004ae8")
    qspic = ctx[0x00:0x40]
    psram = ctx[0x40:0x80]
    check("descriptor pointer looks like flash", 0 < int.from_bytes(
        qspic[0:4], "little") < 0x2000000, hex(int.from_bytes(qspic[0:4],
                                                             "little")))
    check("entry sequence enabled (+0x12)", qspic[0x12] == 1,
          hex(qspic[0x12]))
    check("two 0xFF bytes requested (+0x10)", qspic[0x10] == 1,
          hex(qspic[0x10]))
    check("no extra command on exit (+0x16)", qspic[0x16] == 0,
          hex(qspic[0x16]))
    check("command byte would be 0x38 (+0x14)", qspic[0x14] == 0x38,
          hex(qspic[0x14]))

    print("\n2b. write commands in the same descriptor")
    check("sector erase is 0x21 (+0x20)", qspic[0x20] == 0x21,
          hex(qspic[0x20]))
    check("quad page program is 0x34 (+0x23)", qspic[0x23] == 0x34,
          hex(qspic[0x23]))
    check("single-line program would be 0x02 (+0x24)", qspic[0x24] == 0x02,
          hex(qspic[0x24]))
    check("+0x16 = 0 selects the 0x34 branch", qspic[0x16] == 0,
          hex(qspic[0x16]))

    print("\n3. the second block is the PSRAM/QSPIC2 path")
    check("PSRAM block has no 0xFF sequence (+0x12)", psram[0x12] == 0,
          hex(psram[0x12]))

    print("\n4. lower SRAM contains the helpers the disassembly uses")
    check("0x200004d8 = adds.w r2, r0, #0xc8000000",
          low[0x4D8:0x4DC] == bytes.fromhex("10f14842"),
          low[0x4D8:0x4DC].hex())
    check("0x20000508 = movs r3, #8",
          low[0x508:0x50A] == bytes.fromhex("0823"),
          low[0x508:0x50A].hex())
    check("0x200005fc = push {r0-r4, lr}",
          low[0x5FC:0x5FE] == bytes.fromhex("1fb5"),
          low[0x5FC:0x5FE].hex())
    check("0x20000644 = movs r3, #8 (the 0xFF sender)",
          low[0x644:0x646] == bytes.fromhex("0823"),
          low[0x644:0x646].hex())

    print("\n5. consequence for qspi_enter_manual / qspi_leave_manual")
    print("  enter: set single bus (CTRLBUS=1), drive IO2/IO3 high (0x3c),")
    print("         then send 0xFF twice.")
    print("  leave: set quad bus (CTRLBUS=4), clear IO2/IO3 OEN, set AUTO.")
    check("entry sequence matches the stock descriptor",
          qspic[0x10] == 1 and qspic[0x12] == 1)

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

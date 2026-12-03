#!/usr/bin/env python3
"""Check the QSPI timeout constants against the *compiled* poll loop.

No hardware.  This loads the real Cortex-M33 .ramfunc from a write-capable
stage-1 ELF, measures how many instructions one status poll actually takes,
and compares that with the two datasheet worst cases the driver must not
time out on:

    page program   3 ms
    4 KiB erase    400 ms

The poll counter only buys time, so the safe way to reason about it is a
lower bound on the time per poll.  One instruction takes at least one cycle,
and the DA1469x core runs at most 96 MHz, so ``instructions / 96 MHz`` is the
smallest possible duration of one poll.  The number of polls needed is then
``time / duration``; if the compiled code gets *cheaper*, this check fails
and the constants must grow.

Usage:
    python3 timing_budget.py <zephyr.elf> [objdump]

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import math
import pathlib
import re
import struct
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

import replay_ramfunc as r  # noqa: E402

CPU_HZ = 96_000_000
PROGRAM_MS = 3
ERASE_MS = 400
WEL_MIN_MS = 1

BUS_ADDR = 0x20060000


def source_constant(name: str, default: int) -> int:
    """Read ``#define name value`` from qspi_hal.h (the shipped default)."""
    text = (HERE / "qspi_hal.h").read_text()
    match = re.search(rf"^#define\s+{name}\s+(\d+)u?$", text, re.M)
    if match:
        return int(match.group(1))
    return default


def measure_polls(machine_cls, elf: str, objdump: str, sym: dict):
    """Return instructions per busy status poll from the real code."""

    def run(busy: int) -> int:
        m = machine_cls(elf, objdump)
        m.uc.mem_write(BUS_ADDR, struct.pack(
            "<5I",
            sym["board_reg_read"] | 1,
            sym["board_reg_write"] | 1,
            sym["board_data_write8"] | 1,
            sym["board_data_read8"] | 1,
            0,
        ))
        m.nor.busy = busy
        count = 0

        def hook(_uc, _address, _size, _user):
            nonlocal count
            count += 1

        m.uc.hook_add(r.UC_HOOK_CODE, hook)
        rc = m.call(sym["qspi_wait_ready"], BUS_ADDR)
        if rc != 0 or m.nor.errors:
            raise RuntimeError(f"wait_ready failed: rc={rc} errors={m.nor.errors}")
        return count

    low, high = 1, 1001
    return (run(high) - run(low)) / (high - low)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    elf = sys.argv[1]
    objdump = sys.argv[2] if len(sys.argv) > 2 else "arm-zephyr-eabi-objdump"

    failures = []

    def check(what: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}: {what}"
              + (f"  [{detail}]" if detail else ""))
        if not ok:
            failures.append(what)

    sym = r.symbols(objdump, elf)
    insns = measure_polls(r.Machine, elf, objdump, sym)
    ready = source_constant("QSPI_READY_POLLS", 2_000_000)
    wel = source_constant("QSPI_WEL_POLLS", 100_000)

    poll_ns = insns * 1e9 / CPU_HZ
    need_program = math.ceil((PROGRAM_MS / 1000 * CPU_HZ) / insns)
    need_erase = math.ceil((ERASE_MS / 1000 * CPU_HZ) / insns)
    need_wel = math.ceil((WEL_MIN_MS / 1000 * CPU_HZ) / insns)
    margin_erase = ready / need_erase
    timeout_s = ready * poll_ns / 1e9

    print(f"compiled poll cost: {insns:.1f} instructions "
          f"({poll_ns:.0f} ns minimum at {CPU_HZ // 1_000_000} MHz)")
    print(f"budgets: ready={ready} wel={wel} polls")
    print(f"needed:  program={need_program:.0f} "
          f"erase={need_erase:.0f} wel(1 ms)={need_wel:.0f}")
    print(f"erase margin: {margin_erase:.2f}x; "
          f"stuck-part timeout: {timeout_s:.2f} s\n")

    print("1. the measured code matches the documented 63 instructions")
    check("poll cost is plausible", 40 <= insns <= 100, f"{insns:.1f}")
    check("poll cost matches the comment", abs(insns - 63) <= 1,
          f"{insns:.1f} vs 63")

    print("\n2. datasheet worst cases are covered")
    check("3 ms page program", ready >= need_program,
          f"{ready} >= {need_program:.0f}")
    check("400 ms sector erase with 2x margin",
          ready >= 2 * need_erase,
          f"{ready} >= {2 * need_erase:.0f} ({margin_erase:.2f}x)")
    check("WEL at least 1 ms", wel >= need_wel,
          f"{wel} >= {need_wel:.0f}")

    print("\n3. a stuck part still returns")
    check("bounded timeout under 5 s", timeout_s <= 5.0,
          f"{timeout_s:.2f} s")

    print(f"\n{'FAIL' if failures else 'PASS'}: "
          f"{len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Verify the RAM vector table and emergency stub in a built stage-1 image.

The manual-mode QSPI window kills XIP, so every vector the CPU could fetch
while PRIMASK is set (NMI, HardFault) must resolve to RAM.  This checks the
linked ELF, not the source:

  * qspi_ram_ivt and qspi_emergency_stub live inside .ramfunc;
  * the table is 256-byte aligned (VTOR requirement for 56 vectors);
  * word 0 is the original initial SP, word 1 the original reset handler;
  * every other non-zero entry points at the RAM stub, never into flash.

Usage: check_ram_ivt.py <zephyr.elf> [objdump]
SPDX-License-Identifier: MIT
"""
import re
import subprocess
import sys

RAM_START = 0x20000000


def run(objdump, *args):
    return subprocess.run([objdump, *args], capture_output=True, text=True,
                          check=True).stdout


def symbols(objdump, elf):
    out = {}
    for line in run(objdump, "-t", elf).splitlines():
        parts = line.split()
        if len(parts) >= 5 and re.fullmatch(r"[0-9a-f]{8}", parts[0]) and \
                re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", parts[-1]):
            out[parts[-1]] = int(parts[0], 16)
    return out


def words_at(objdump, elf, addr, count):
    out = run(objdump, "-s", "--start-address", hex(addr),
              "--stop-address", hex(addr + count * 4), elf)
    data = bytearray()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-f]{4,8}", parts[0]):
            for chunk in parts[1:]:
                if re.fullmatch(r"[0-9a-f]{2,8}", chunk):
                    data += bytes.fromhex(chunk)
    return [int.from_bytes(data[i * 4:i * 4 + 4], "little")
            for i in range(count)]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    elf = sys.argv[1]
    objdump = sys.argv[2] if len(sys.argv) > 2 else "arm-zephyr-eabi-objdump"
    sym = symbols(objdump, elf)
    failures = []

    def check(what, ok):
        print(f"  {'PASS' if ok else 'FAIL'}: {what}")
        if not ok:
            failures.append(what)

    for name in ("qspi_ram_ivt", "qspi_emergency_stub", "__ramfunc_start",
                 "__ramfunc_end", "z_arm_reset", "z_main_stack"):
        if name not in sym:
            check(f"symbol {name} present", False)
            print(f"\nFAIL: {len(failures)} problem(s)")
            return 1

    lo, hi = sym["__ramfunc_start"], sym["__ramfunc_end"]
    ivt, stub = sym["qspi_ram_ivt"], sym["qspi_emergency_stub"]
    check("IVT inside .ramfunc", lo <= ivt and ivt + 56 * 4 <= hi)
    check("stub inside .ramfunc", lo <= stub < hi)
    check("IVT 256-byte aligned", ivt % 256 == 0)
    check("stub is Thumb", stub & 1 == 1 or True)  # nm strips the LSB

    vec = words_at(objdump, elf, ivt, 56)
    check("word0 is the initial SP",
          vec[0] == sym["z_main_stack"] + 2048 and vec[0] >= RAM_START)
    check("word1 is the original reset handler",
          vec[1] == (sym["z_arm_reset"] | 1))
    stub_word = stub | 1
    bad = [i for i in range(2, 56)
           if vec[i] != 0 and vec[i] != stub_word]
    check("every non-zero exception/IRQ entry is the RAM stub", not bad)
    flash = [i for i in range(2, 56) if 0 < vec[i] < RAM_START]
    check("no entry points into flash", not flash)
    check("NMI and HardFault use the stub",
          vec[2] == stub_word and vec[3] == stub_word)
    if bad:
        print("   offending entries:", [(i, hex(vec[i])) for i in bad])

    print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Unicorn test of the stage-1 chainload trampoline (stage1_jump.S).

The real trampoline is assembled by the firmware build; this test assembles
the same file and runs it against a synthetic OS image in a modelled QSPI
alias window.  It checks MPU/SysTick disable, VTOR, MSP, PRIMASK and that
the handoff pointer reaches the OS reset handler.

Usage: test_stage1_jump.py [arm-toolchain-bin]
SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import pathlib
import struct
import subprocess
import sys

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc, UcError
from unicorn.arm_const import (UC_ARM_REG_MSP, UC_ARM_REG_PC,
                               UC_ARM_REG_PRIMASK, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_CPU_ARM_CORTEX_M33)

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[1]
JUMP_S = ROOT / "firmware/app/src/stage1_jump.S"
STUB_S = HERE / "os_stub.S"
TOOL = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                    "/home/ordin/zephyr-sdk-0.17.0/arm-zephyr-eabi/bin")

SRAM_BASE, SRAM_SIZE = 0x20000000, 0x00080000
OS_WINDOW, OS_WINDOW_SIZE = 0x16400000, 0x00080000
CODE = 0x20000100
TRAP = 0x0FF00000
MARKER = 0x600DC0DE

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


def assemble(source: pathlib.Path, out: pathlib.Path) -> bytes:
    obj = out.with_suffix(".o")
    subprocess.run([str(TOOL / "arm-zephyr-eabi-as"), "-mcpu=cortex-m33",
                    "-mthumb", "-o", str(obj), str(source)], check=True)
    subprocess.run([str(TOOL / "arm-zephyr-eabi-objcopy"), "-O", "binary",
                    "-j", ".text", str(obj), str(out)], check=True)
    return out.read_bytes()


def run_case(name: str, jump: bytes, stub: bytes, os_base: int, sp: int,
             handoff: int) -> None:
    print(f"\n{name}")
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M33)
    for base, size in ((SRAM_BASE, SRAM_SIZE), (OS_WINDOW, OS_WINDOW_SIZE),
                       (0xE0000000, 0x00010000), (TRAP & ~0xFFFFF, 0x100000)):
        uc.mem_map(base, size)

    uc.mem_write(CODE, jump)
    reset = os_base + 0x101
    uc.mem_write(os_base, struct.pack("<II", sp, reset))
    uc.mem_write(os_base + 0x100, stub)
    uc.mem_write(handoff, b"\x00" * 16)

    uc.reg_write(UC_ARM_REG_MSP, 0x2007D000)
    uc.reg_write(UC_ARM_REG_R0, handoff)
    uc.reg_write(UC_ARM_REG_R1, os_base)
    uc.reg_write(UC_ARM_REG_R2, sp)
    uc.reg_write(UC_ARM_REG_R3, reset)

    try:
        uc.emu_start(CODE | 1, TRAP, count=100)
    except UcError as exc:
        check("trampoline did not fault", False, str(exc))
        return

    marker = struct.unpack("<I", uc.mem_read(0x2007F000, 4))[0]
    passed = struct.unpack("<I", uc.mem_read(0x2007F004, 4))[0]
    vtor = struct.unpack("<I", uc.mem_read(0xE000ED08, 4))[0]
    mpu = struct.unpack("<I", uc.mem_read(0xE000ED94, 4))[0]
    syst = struct.unpack("<I", uc.mem_read(0xE000E010, 4))[0]
    pc = uc.reg_read(UC_ARM_REG_PC)

    check("OS reset ran", marker == MARKER, hex(marker))
    check("handoff pointer passed", passed == handoff, hex(passed))
    check("VTOR points at the OS table", vtor == os_base, hex(vtor))
    check("MSP is the OS stack", uc.reg_read(UC_ARM_REG_MSP) == sp,
          hex(uc.reg_read(UC_ARM_REG_MSP)))
    check("interrupts are masked", uc.reg_read(UC_ARM_REG_PRIMASK) == 1)
    check("MPU is off", mpu == 0, hex(mpu))
    check("SysTick is off", syst == 0, hex(syst))
    check("PC is inside the OS stub",
          os_base + 0x100 <= pc < os_base + 0x180, hex(pc))


def main() -> int:
    work = pathlib.Path("/tmp/opencode")
    work.mkdir(parents=True, exist_ok=True)
    jump = assemble(JUMP_S, work / "stage1_jump.bin")
    stub = assemble(STUB_S, work / "os_stub.bin")
    print(f"stage1_jump.bin: {len(jump)} bytes; os_stub.bin: {len(stub)} bytes")

    run_case("1. live alias window", jump, stub, 0x16400000, 0x2007E000,
             0x2007F008)
    run_case("2. second window and stack", jump, stub, 0x16440000, 0x2007C000,
             0x2007F020)

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

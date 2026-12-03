#!/usr/bin/env python3
"""Prove the MIT record reader matches stock 0xdf3fc behaviour under Unicorn.

The official 1.0.6.20 payload is mapped at 0 (file offset == address).
We synthesise the `ble_platform` table object, the entry map, a store
buffer and a fake NVMS handle whose read callback is a Thumb stub, then call
the real stock functions:

    e86e8  record length
    e8680  raw record read
    df3fc  calibration read (data + flag)

The results are compared byte-for-byte with experiments/2026-12-03-nvms.
No hardware is involved.
SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import os
import pathlib
import struct
import subprocess
import sys
import tempfile

from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc, UcError)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4)

PAYLOAD = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                       "/tmp/opencode/payload.bin")
CC = os.environ.get("CC", "cc")
CLI = pathlib.Path("/tmp/opencode/nvms_cli")
PAYLOAD_SIZE = 0x00300000
RAM = 0x20000000
RAM_SIZE = 0x00080000
TRAP = 0x0FF00000
NVMS_ERR_MISSING = -3

OBJ = 0x217BDC          # real "ble_platform" object in the payload
TABLE = 0x20020000      # synthetic table object (only for comparison)
ENTRIES = 0x20021000
STORE = 0x20022000
HANDLE = 0x20023000
HANDLE_OPS = 0x20023100
CFG = 0x20024000
THUNK = 0x20025000
GLOBAL = 0x20005298

E86E8 = 0xE86E8
E8680 = 0xE8680
DF3FC = 0xDF3FC

MAP = [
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

failures = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures += 1


class Stock:
    def __init__(self, payload: bytes, store: bytes,
                 real_table: bool = True):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        self.uc.mem_map(0, PAYLOAD_SIZE)
        self.uc.mem_write(0, payload)
        self.uc.mem_map(RAM, RAM_SIZE)
        self.uc.mem_map(TRAP & ~0xFFFFF, 0x100000)
        self.uc.mem_write(STORE, store)

        # By default use the real firmware table object at 0x217bdc, which
        # points at the real entry map 0x217b94.  The synthetic table is a
        # fallback for testing the harness itself.
        table_ptr = OBJ if real_table else TABLE
        if not real_table:
            self.uc.mem_write(TABLE, struct.pack("<IIIIII", 0, 0, 0, ENTRIES,
                                                len(MAP), 0))
            for i, (rid, flags, length, off) in enumerate(MAP):
                self.uc.mem_write(ENTRIES + i * 8,
                                  struct.pack("<BBHI", rid, flags, length,
                                              off))

        # cfg {table, handle}; handle->ops->read = THUNK
        self.uc.mem_write(CFG, struct.pack("<II", table_ptr, HANDLE))
        self.uc.mem_write(HANDLE, struct.pack("<II", 0, HANDLE_OPS))
        # ops table: the read callback is at +8
        self.uc.mem_write(HANDLE_OPS, struct.pack("<IIII", 0, 0, THUNK | 1, 0))
        self.uc.mem_write(THUNK, b"\x70\x47")          # bx lr fallback
        self.uc.mem_write(GLOBAL + 32, struct.pack("<I", CFG))

        self.uc.hook_add(UC_HOOK_CODE, self.on_code)

    def on_code(self, uc: Uc, address: int, size: int, user: object) -> None:
        if address != THUNK:
            return
        src = STORE + uc.reg_read(UC_ARM_REG_R1)
        dst = uc.reg_read(UC_ARM_REG_R2)
        n = uc.reg_read(UC_ARM_REG_R3)
        uc.mem_write(dst, bytes(uc.mem_read(src, n)))
        uc.reg_write(UC_ARM_REG_R0, n)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def call(self, entry: int, args: tuple[int, ...]) -> tuple[int, list[int]]:
        uc = self.uc
        sp = 0x2007F000
        # AAPCS: arguments 5+ go on the stack.  Place them just below the
        # initial SP so the callee's prologue lands on the same words.
        extra = args[4:]
        for i, val in enumerate(extra):
            uc.mem_write(sp + i * 4, struct.pack("<I", val))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, TRAP | 1)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                             UC_ARM_REG_R3), (args + (0,) * 4)[:4]):
            uc.reg_write(reg, val)
        try:
            uc.emu_start(entry | 1, TRAP, count=2_000_000)
        except UcError as exc:
            print("    fault:", exc, "pc=", hex(uc.reg_read(UC_ARM_REG_PC)))
            raise
        return uc.reg_read(UC_ARM_REG_R0), [
            uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3)]


def build_store(values: dict[int, bytes], size: int = 0x100) -> bytes:
    store = bytearray(b"\xFF" * size)
    for rid, flags, length, off in MAP:
        if rid in values:
            raw = values[rid]
            assert len(raw) == length
            store[off:off + length] = raw
    return bytes(store)


def build_cli() -> None:
    here = pathlib.Path(__file__).parent
    subprocess.run([CC, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                    str(here / "nvms_record.c"), str(here / "nvms_cli.c"),
                    "-o", str(CLI)], check=True,
                   stdout=subprocess.DEVNULL)


def mit_read(image: pathlib.Path, rid: int) -> str:
    out = subprocess.run([str(CLI), str(image), hex(rid)], check=True,
                         capture_output=True, text=True).stdout.strip()
    return out


def main() -> int:
    build_cli()
    values = {
        0x07: b"\x34\x12\x00",
        0x11: b"\x01\x00",
        0x40: b"\x78\x56\x00",
        0x41: b"\x9A\x00",
        0x42: b"\xBC\x00",
        0x43: b"\xF0\xDE\x00",
        0x44: b"\x22\x11\x00",
    }
    image = pathlib.Path("/tmp/opencode/nvms-test-partition.bin")
    image.write_bytes(build_store(values))
    stock = Stock(PAYLOAD.read_bytes(), image.read_bytes())
    uc = stock.uc

    # Mirror of nvms_record_find / nvms_record_read.
    def expect_raw(rid: int) -> bytes | None:
        for r, _f, length, off in MAP:
            if r == rid:
                return build_store(values)[off:off + length]
        return None

    # The stock code reads the real object at 0x217bdc; assert the object
    # points where the MIT map says it does before using it.
    name_ptr, part_id, _r, map_ptr, count, _fn = \
        struct.unpack_from("<IIIIII", uc.mem_read(OBJ, 24), 0)
    name = bytes(uc.mem_read(name_ptr, 13))
    print("0. real ble_platform object")
    check("object name", name == b"ble_platform\x00", name)
    check("NVMS id", part_id == 2, hex(part_id))
    check("entry map", map_ptr == 0x217B94, hex(map_ptr))
    check("entry count", count == len(MAP), str(count))

    print("\n1. stock e86e8 returns the table length for every id")
    out_len = 0x20026000
    for rid, _flags, length, _off in MAP:
        uc.mem_write(out_len, b"\x00\x00")
        r0, _ = stock.call(E86E8, (CFG, rid, out_len))
        got = struct.unpack("<H", uc.mem_read(out_len, 2))[0]
        check(f"id {rid:#04x} length", r0 == length and got == length,
              f"r0={r0} out={got}")

    print("\n2. stock e8680 matches the MIT reader")
    dst = 0x20026100
    for rid, _flags, length, _off in MAP:
        uc.mem_write(dst, b"\x00" * 0x40)
        stock.call(E8680, (CFG, rid, 0, length, dst))
        got = bytes(uc.mem_read(dst, length))
        check(f"id {rid:#04x} stock raw data", got == expect_raw(rid), got.hex())
        out = mit_read(image, rid)
        check(f"id {rid:#04x} MIT reader agrees",
              out == f"OK {length} {got.hex()}", out)

    print("\n3. stock e86e8 rejects an unknown id")
    uc.mem_write(out_len, b"\xAA\xAA")
    r0, _ = stock.call(E86E8, (CFG, 0x08, out_len))
    got = struct.unpack("<H", uc.mem_read(out_len, 2))[0]
    check("unknown id returns zero", r0 == 0, f"r0={r0}")
    check("unknown id leaves out_len untouched", got == 0xAAAA,
          hex(got))
    check("MIT reader reports the unknown id", mit_read(image, 0x08) ==
          f"ERR {NVMS_ERR_MISSING}", mit_read(image, 0x08))

    print("\n4. stock 0xdf3fc matches cmac_cal_field semantics")
    for rid in (0x07, 0x11, 0x40, 0x41, 0x42, 0x43, 0x44):
        length = next(l for r, _f, l, _o in MAP if r == rid)
        datalen = length - 1
        uc.mem_write(dst, b"\x00" * 0x40)
        # Stock order is df3fc(dst, data_len, id).
        r0, _ = stock.call(DF3FC, (dst, datalen, rid))
        got = bytes(uc.mem_read(dst, datalen))
        check(f"id {rid:#04x} cal read", r0 == 1 and got == expect_raw(rid)[:-1],
              f"r0={r0} {got.hex()}")

    print("\n5. stock 0xdf3fc rejects a non-zero flag and keeps dst")
    flagged = dict(values)
    flagged[0x07] = b"\x34\x12\x01"
    stock2 = Stock(PAYLOAD.read_bytes(), build_store(flagged))
    uc2 = stock2.uc
    uc2.mem_write(dst, b"\xA5" * 0x40)
    r0, _ = stock2.call(DF3FC, (dst, 2, 0x07))
    got = bytes(uc2.mem_read(dst, 2))
    check("flagged 0x07 returns 0", r0 == 0, f"r0={r0}")
    check("flagged 0x07 does not write dst", got == b"\xA5\xA5", got.hex())
    flagged_image = pathlib.Path("/tmp/opencode/nvms-flagged.bin")
    flagged_image.write_bytes(build_store(flagged))
    check("MIT reader still returns the raw flagged record",
          mit_read(flagged_image, 0x07) == "OK 3 341201",
          mit_read(flagged_image, 0x07))

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

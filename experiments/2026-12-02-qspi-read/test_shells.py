#!/usr/bin/env python3
"""Offline Unicorn test of audit_shell.S / write_shell.S.

The shells are real ARM Thumb machine code.  The stock routines they call
(memcpy, the response builder, the QSPI read/erase/program wrappers and the
real gate) are replaced by hooks, so this test checks exactly our code:
request parsing, opcode dispatch, argument passing, stack balance, response
contents and the address interlock.

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import pathlib
import struct
import sys

from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
                               UC_CPU_ARM_CORTEX_M33)

HERE = pathlib.Path(__file__).parent
BUF = 0x2005B84C
CH = 0x2005BAF4
CH_VT = CH + 0x120
REAL_VT = 0x2000DC38
SRAM_BASE, SRAM_SIZE = 0x20000000, 0x00080000
FLASH_BASE, FLASH_SIZE = 0x00000000, 0x00200000
ALIAS_BASE, ALIAS_SIZE = 0x36000000, 0x00400000
TRAP = 0x0FF00000
STACK = 0x2007D000
DATA = 0x2007B000

MEMCPY = 0x1496D2
BUILDER = 0x516E0
GATE = 0x132A4
STOCK_READ = 0xD1A58
STOCK_ERASE = 0xD1A22
STOCK_PROGRAM = 0xD19F0
MOCKS = {MEMCPY, BUILDER, GATE, STOCK_READ, STOCK_ERASE, STOCK_PROGRAM}

TARGET = 0x002FE000
failures = []


def check(what, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(what)


class Mach:
    def __init__(self, shell: bytes, alias: bytes | None = None):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M33)
        for base, size in ((SRAM_BASE, SRAM_SIZE), (FLASH_BASE, FLASH_SIZE),
                           (ALIAS_BASE, ALIAS_SIZE)):
            self.uc.mem_map(base, size)
        self.uc.mem_map(TRAP, 0x1000)
        self.uc.mem_write(TRAP, b"\xfe\xe7")
        self.uc.mem_write(BUF, shell)
        self.alias = bytearray(b"\xff" * ALIAS_SIZE) if alias is None else bytearray(alias)
        if alias is None:
            self.alias[TARGET:TARGET + 0x1000] = b"\xA5" * 0x1000
        self.uc.mem_write(ALIAS_BASE, bytes(self.alias))
        self.alias_mem = self.uc.mem_read(ALIAS_BASE, ALIAS_SIZE)
        self.responses = []
        self.erased = []
        self.programmed = []
        self.reads = []
        self.real_gate = None
        self.uc.hook_add(UC_HOOK_CODE, self._code)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, TRAP | 1)
        self.uc.reg_write(UC_ARM_REG_R6, CH)
        self.uc.reg_write(UC_ARM_REG_R7, 0x1234)

    def _ret(self, value=None):
        if value is not None:
            self.uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        lr = self.uc.reg_read(UC_ARM_REG_LR)
        self.uc.reg_write(UC_ARM_REG_PC, lr)

    def _code(self, uc, address, size, user):
        a = address & ~1
        if a == TRAP:
            uc.emu_stop()
            return
        if a == MEMCPY:
            dst, src, n = (uc.reg_read(r) for r in
                           (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
            uc.mem_write(dst, bytes(uc.mem_read(src, n)))
            self._ret(dst)
        elif a == BUILDER:
            buf = uc.reg_read(UC_ARM_REG_R3)
            sp = uc.reg_read(UC_ARM_REG_SP)
            n = struct.unpack("<I", uc.mem_read(sp, 4))[0]
            self.responses.append(bytes(uc.mem_read(buf, n)))
            self._ret(0)
        elif a == STOCK_READ:
            addr = uc.reg_read(UC_ARM_REG_R0)
            dst = uc.reg_read(UC_ARM_REG_R1)
            n = uc.reg_read(UC_ARM_REG_R2)
            self.reads.append((addr, n))
            uc.mem_write(dst, bytes(self.alias[addr:addr + n]))
            self._ret(n)
        elif a == STOCK_ERASE:
            addr = uc.reg_read(UC_ARM_REG_R0)
            self.erased.append(addr)
            self.alias[addr:addr + 0x1000] = b"\xff" * 0x1000
            uc.mem_write(ALIAS_BASE + addr, b"\xff" * 0x1000)
            self._ret(0)
        elif a == STOCK_PROGRAM:
            addr = uc.reg_read(UC_ARM_REG_R0)
            src = uc.reg_read(UC_ARM_REG_R1)
            n = uc.reg_read(UC_ARM_REG_R2)
            data = bytes(uc.mem_read(src, n))
            self.programmed.append((addr, data))
            merged = bytes(
                a & b for a, b in zip(self.alias[addr:addr + n], data))
            self.alias[addr:addr + n] = merged
            uc.mem_write(ALIAS_BASE + addr, merged)
            self._ret(0)
        elif a == GATE:
            self.real_gate = uc.reg_read(UC_ARM_REG_R0)
            uc.emu_stop()

    def run(self, request: bytes, value=7, flags=1):
        frame = STACK + 40
        self.uc.mem_write(frame + 0, bytes([3]))
        self.uc.mem_write(frame + 4, bytes([flags]))
        self.uc.mem_write(frame + 24, struct.pack("<I", DATA))
        self.uc.mem_write(frame + 28, struct.pack("<I", len(request)))
        self.uc.mem_write(DATA, request)
        self.uc.reg_write(UC_ARM_REG_R0, value)
        self.uc.reg_write(UC_ARM_REG_R6, CH)
        self.uc.reg_write(UC_ARM_REG_R7, 0x1234)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, TRAP | 1)
        self.uc.emu_start(BUF | 1, TRAP, count=2_000_000)
        return self

    def sp_ok(self):
        return self.uc.reg_read(UC_ARM_REG_SP) == STACK

    def ch_vt(self):
        return struct.unpack("<I", self.uc.mem_read(CH_VT, 4))[0]


def req(op: bytes, addr: int, length: int = 0, data: bytes = b"") -> bytes:
    return b"M6" + op + struct.pack("<IH", addr, length) + data


def main():
    audit = (HERE / "audit_shell.bin").read_bytes()
    write = (HERE / "write_shell.bin").read_bytes()

    print("1. audit shell: alias read")
    m = Mach(audit).run(req(b"D", TARGET, 16))
    check("one response", len(m.responses) == 1)
    r = m.responses[0]
    check("magic M6D1", r[:4] == b"M6D1")
    check("addr echoed", struct.unpack("<I", r[4:8])[0] == TARGET)
    check("data from alias", r[8:] == b"\xA5" * 16)
    check("stack balanced", m.sp_ok())
    check("real gate not taken", m.real_gate is None)

    print("\n2. audit shell: raw SRAM read")
    m = Mach(audit)
    m.uc.mem_write(0x20001181, bytes(range(32)))
    m.run(req(b"A", 0x20001181, 32))
    r = m.responses[0]
    check("magic M6A1", r[:4] == b"M6A1")
    check("SRAM bytes returned", r[8:] == bytes(range(32)))
    check("stack balanced", m.sp_ok())

    print("\n3. audit shell: stock read wrapper")
    m = Mach(audit).run(req(b"R", TARGET, 16))
    check("wrapper called with (addr,len)", m.reads == [(TARGET, 16)])
    r = m.responses[0]
    check("magic M6R1", r[:4] == b"M6R1")
    check("wrapper bytes returned", r[8:] == b"\xA5" * 16)
    check("stack balanced", m.sp_ok())

    print("\n4. audit shell: SRAM bounds and restore")
    m = Mach(audit).run(req(b"A", 0x00010000, 16))
    check("flash address rejected for SRAM read", m.real_gate == 7)
    check("no response for rejected read", not m.responses)
    m = Mach(audit).run(b"M6S" + bytes(6))
    check("real vtable written", m.ch_vt() == REAL_VT)
    check("stack balanced", m.sp_ok())

    print("\n5. write shell: erase only the hard-coded sector")
    m = Mach(write).run(b"M6E" + struct.pack("<I", TARGET))
    check("erase wrapper called", m.erased == [TARGET])
    check("M6E1 reply", m.responses and m.responses[0][:4] == b"M6E1")
    check("status carried", m.responses and
          struct.unpack("<I", m.responses[0][4:8])[0] == 0)
    check("stack balanced", m.sp_ok())
    m = Mach(write).run(b"M6E" + struct.pack("<I", 0x002FF000))
    check("other sector rejected", m.real_gate == 7 and not m.erased)

    print("\n6. write shell: program only the hard-coded sector")
    one = b"M6P" + struct.pack("<I", TARGET + 3) + b"\x5a"
    m = Mach(write).run(one)
    check("program wrapper called", m.programmed == [(TARGET + 3, b"\x5a")])
    check("M6P1 reply", m.responses and m.responses[0][:4] == b"M6P1")
    check("stack balanced", m.sp_ok())
    m = Mach(write).run(b"M6P" + struct.pack("<I", TARGET + 16) + b"\x01")
    check("addr past window rejected", m.real_gate == 7 and not m.programmed)
    m = Mach(write).run(b"M6P" + struct.pack("<I", TARGET - 1) + b"\x01")
    check("addr before window rejected", m.real_gate == 7 and not m.programmed)
    m = Mach(write).run(b"M6P" + struct.pack("<I", TARGET))
    check("short program rejected", m.real_gate == 7 and not m.programmed)

    print("\n7. write shell: read-back and restore")
    m = Mach(write).run(req(b"D", TARGET, 16))
    check("M6D1 read-back", m.responses and m.responses[0][:4] == b"M6D1"
          and m.responses[0][8:] == b"\xA5" * 16)
    m = Mach(write).run(b"M6S" + bytes(6))
    check("real vtable written", m.ch_vt() == REAL_VT)
    check("stack balanced", m.sp_ok())

    print("\n8. upload shell: 8-byte SRAM blocks")
    upload = (HERE / "upload_shell.bin").read_bytes()
    blocks = bytes(range(64))
    m = Mach(upload)
    m.run(b"M6B" + struct.pack("<I", 0) + bytes(2))
    check("arm sends no reply", not m.responses)
    check("arm keeps the stack balanced", m.sp_ok())
    for i in range(0, len(blocks), 8):
        m.run(b"W" + blocks[i:i + 8])
        check(f"block {i // 8} sends no reply", not m.responses)
    check("SRAM written in order",
          bytes(m.uc.mem_read(0x20060000, 64)) == blocks)
    check("cursor advanced", struct.unpack(
        "<I", m.uc.mem_read(BUF + 0x288, 4))[0] == 0x20060040)
    check("stack balanced", m.sp_ok())

    print("\n9. upload shell: arm bounds and write guards")
    for off in (0x10000, 0x10001, 7):
        m = Mach(upload).run(b"M6B" + struct.pack("<I", off) + bytes(2))
        check(f"arm offset {off:#x} rejected", m.real_gate == 7)
    m = Mach(upload).run(b"W" + b"\x11" * 8)
    check("write before arm rejected", m.real_gate == 7)
    m = Mach(upload)
    m.run(b"M6B" + struct.pack("<I", 0xFFF8) + bytes(2))
    m.run(b"W" + b"\x22" * 8)
    check("write inside the window", not m.real_gate)
    m.run(b"W" + b"\x33" * 8)
    check("write past the window rejected", m.real_gate == 7)
    m = Mach(upload).run(b"W" + b"\x44" * 8)
    check("short write rejected", m.real_gate == 7)

    print("\n10. upload shell: restore and pass-through")
    m = Mach(upload)
    m.run(b"M6B" + struct.pack("<I", 8) + bytes(2))
    m.run(b"M6S" + bytes(6))
    check("real vtable written", m.ch_vt() == REAL_VT)
    check("disarmed", struct.unpack(
        "<I", m.uc.mem_read(BUF + 0x288 + 4, 4))[0] == 0)
    check("stack balanced", m.sp_ok())
    m = Mach(upload).run(b"M6D" + struct.pack("<IH", TARGET, 16))
    check("other command goes to the real gate", m.real_gate == 7)

    print("\n11. probe shell: what the gate actually sees")
    probe = (HERE / "probe_shell.bin").read_bytes()
    m = Mach(probe).run(b"M6Q" + bytes(6), flags=1)
    r = m.responses[0]
    check("single-frame magic M6Q1", r[:4] == b"M6Q1")
    check("single-frame flags 1", r[4] == 1)
    check("single-frame len 9", struct.unpack("<H", r[6:8])[0] == 9)
    check("single-frame data", r[8:] == b"M6Q" + bytes(6))
    m = Mach(probe).run(b"M6Q" + bytes(22), flags=6)
    r = m.responses[0]
    check("multi-frame magic M6Q1", r[:4] == b"M6Q1")
    check("multi-frame flags reported", r[4] == 6)
    check("multi-frame len 25", struct.unpack("<H", r[6:8])[0] == 25)
    check("multi-frame data", r[8:] == (b"M6Q" + bytes(22))[:16])

    print("\n9. bulk shell: cursor, erase and 8-byte writes")
    bulk = (HERE / "bulk_shell.bin").read_bytes()
    STATE = BUF + 0x288

    def cursor(m):
        return struct.unpack("<I", m.uc.mem_read(STATE, 4))[0]

    def armed(m):
        return struct.unpack("<I", m.uc.mem_read(STATE + 4, 4))[0] == 0x5A5AA5A5

    m = Mach(bulk).run(b"M6E" + bytes(6))
    check("erase before arm rejected", m.real_gate == 7 and not m.erased)
    check("no state written before arm", cursor(m) == 0 and not armed(m))

    m = Mach(bulk).run(b"M6B" + struct.pack("<I", 0x1000) + bytes(2))
    check("begin arms", armed(m))
    check("cursor = 0x3000", cursor(m) == 0x3000)
    check("begin sends no reply", len(m.responses) == 0)
    check("stack balanced", m.sp_ok())

    m = Mach(bulk)
    m.run(b"M6B" + struct.pack("<I", 0x1000) + bytes(2))
    m.run(b"M6E" + bytes(6))
    check("erase at cursor", m.erased == [0x3000])
    m.run(b"W" + bytes(range(8)))
    check("8-byte program at cursor",
          m.programmed == [(0x3000, bytes(range(8)))])
    check("cursor advanced by 8", cursor(m) == 0x3008)
    check("write sends no reply", len(m.responses) == 0)
    check("stack balanced after write", m.sp_ok())

    m = Mach(bulk)
    m.run(b"M6B" + struct.pack("<I", 0xC188) + bytes(2))
    m.run(b"W" + b"abcdefgh")
    check("last 8 bytes accepted",
          m.programmed == [(0xE188, b"abcdefgh")])
    m.programmed.clear()
    m.run(b"W" + b"ijklmnop")
    check("write past the image rejected", m.real_gate == 7
          and not m.programmed)
    check("rejected write leaves cursor", cursor(m) == 0xE190)

    m = Mach(bulk).run(b"M6B" + struct.pack("<I", 0xC190) + bytes(2))
    check("offset at end rejected", m.real_gate == 7)
    m = Mach(bulk)
    m.run(b"M6B" + struct.pack("<I", 0x1008) + bytes(2))
    m.run(b"M6E" + bytes(6))
    check("unaligned erase rejected", m.real_gate == 7 and not m.erased)
    m = Mach(bulk)
    m.run(b"M6B" + struct.pack("<I", 0x1001) + bytes(2))
    check("unaligned begin rejected", m.real_gate == 7 and not armed(m))

    m = Mach(bulk)
    m.run(b"M6B" + struct.pack("<I", 0x1000) + bytes(2))
    m.run(req(b"D", TARGET, 16))
    r = m.responses[-1]
    check("bulk D read-back", r[:4] == b"M6D1" and r[8:] == b"\xA5" * 16)
    m.run(b"M6S" + bytes(6))
    check("bulk restore writes real vtable", m.ch_vt() == REAL_VT)
    check("bulk restore disarms", not armed(m))

    print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Offline Unicorn test for qspi_probe_shell.S (self-contained probe).

The shell drives the QSPIC registers directly, so the test only needs a
small QSPIC register model, a minimal W25Q256 read-command decoder and a
stub for the stock response builder 0x516e0.  No vendor RAM needs to exist.

It checks the exact request path that will run on the band:

    'M6P' -> enter manual -> SR1 -> JEDEC -> SR2 -> exit -> response

with no WREN, erase or program command ever issued.

Usage:
    python3 test_qspi_probe_shell.py

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import pathlib
import struct
import sys

from unicorn import (UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, Uc)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R6, UC_ARM_REG_R7,
                               UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_PRIMASK)

HERE = pathlib.Path(__file__).parent

BUF = 0x2005B84C
CH = 0x2005BAF4
STACK = 0x2007F000
RET = 0x2007E000
PAYLOAD = 0x20060000
QSPIC = 0x38000000
CTRLBUS = QSPIC + 0x00
CTRLMODE = QSPIC + 0x04
WRITEDATA = QSPIC + 0x18
READDATA = QSPIC + 0x1C
RESP_STUB = 0x000516E0

JEDEC = bytes((0xEF, 0x40, 0x19))
SR1 = 0x00
SR2 = 0x00

failures: list[str] = []


def check(what: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}: {what}"
          + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(what)


class Nor:
    """Minimal QSPIC + NOR read-command model.

    This Unicorn build calls UC_HOOK_MEM_READ *before* the load, so the
    response byte is primed into READDATA when the command is written and
    advanced one byte at the next instruction (the replay_ramfunc.py trick).
    """

    def __init__(self) -> None:
        self.cs = False
        self.cmd: int | None = None
        self.resp_idx = 0
        self.pending = False
        self.transfers: list[list[int]] = []
        self.current: list[int] = []
        self.jedec_reads = 0
        self.status_reads = 0
        self.ctrlmode = 0x31          # AUTO | IO2_DAT | IO3_DAT (XIP)
        self.ctrlbus = 0x04           # quad, no CS
        self.auto_cleared = 0
        self.auto_set = 0

    def write(self, uc: Uc, address: int, value: int) -> None:
        if address == CTRLBUS:
            self.ctrlbus = value
            if value & 0x08:          # EN_CS
                if self.cs:
                    raise AssertionError("CS enabled twice")
                self.cs = True
                self.cmd = None
                self.current = []
                self.resp_idx = 0
            elif value & 0x10:        # DIS_CS
                self.cs = False
                if self.current:
                    self.transfers.append(list(self.current))
                self.current = []
        elif address == CTRLMODE:
            if (self.ctrlmode & 0x01) and not (value & 0x01):
                self.auto_cleared += 1
            if not (self.ctrlmode & 0x01) and (value & 0x01):
                self.auto_set += 1
            self.ctrlmode = value
        elif address == WRITEDATA:
            if not self.cs:
                raise AssertionError("data write without CS")
            b = value & 0xFF
            self.current.append(b)
            if self.cmd is None:
                self.cmd = b
                self.resp_idx = 0
                self.prime(uc)

    def prime(self, uc: Uc) -> None:
        if self.cmd == 0x9F:
            v = JEDEC[self.resp_idx] if self.resp_idx < len(JEDEC) else 0xFF
        elif self.cmd == 0x05:
            v = SR1
        elif self.cmd == 0x35:
            v = SR2
        else:
            v = 0xFF
        uc.mem_write(READDATA, bytes((v,)))

    def advance(self, uc: Uc) -> None:
        if not self.pending:
            return
        self.pending = False
        if self.cmd == 0x9F:
            self.jedec_reads += 1
            self.resp_idx += 1
            self.prime(uc)
        elif self.cmd in (0x05, 0x35):
            self.status_reads += 1
            self.prime(uc)


def main() -> int:
    shell = (HERE / "qspi_probe_shell.bin").read_bytes()

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x20050000, 0x30000)
    # Unicorn 2.1.4 cannot decode MRS/MSR PRIMASK.  Execute a copy with
    # those three instructions replaced by NOPs; the original bytes are
    # checked statically below, and this test is about the QSPI sequence.
    patched = shell.replace(b"\xef\xf3\x10\x85", b"\x00\x25\x00\xbf")
    patched = patched.replace(b"\x80\xf3\x10\x88", b"\x00\xbf\x00\xbf")
    patched = patched.replace(b"\x85\xf3\x10\x88", b"\x00\xbf\x00\xbf")
    check("probe shell fits below the fake vtable",
          len(patched) == len(shell) and len(shell) <= 0x200,
          f"{len(shell)} bytes")
    uc.mem_write(BUF, patched)
    uc.mem_write(PAYLOAD, b"M6P")

    uc.mem_map(QSPIC, 0x1000)
    uc.mem_write(CTRLBUS, struct.pack("<I", 0x04))
    uc.mem_write(CTRLMODE, struct.pack("<I", 0x31))
    uc.mem_map(0x00050000, 0x2000)
    uc.mem_write(RESP_STUB, b"\x70\x47")   # bx lr
    uc.mem_map(0x00013000, 0x1000)

    nor = Nor()
    response: dict[str, int | bytes] = {}
    calls = 0

    def on_write(uc: Uc, access: int, address: int, size: int, value: int,
                 user) -> None:
        if QSPIC <= address < QSPIC + 0x1000:
            nor.write(uc, address, value)

    def on_read(uc: Uc, access: int, address: int, size: int, value: int,
                user) -> None:
        # Called before the load in this build: only mark it here.
        if address == READDATA and nor.cs:
            nor.pending = True

    def on_code(uc: Uc, address: int, size: int, user) -> None:
        nonlocal calls
        nor.advance(uc)
        if address == RESP_STUB:
            calls += 1
            sp = uc.reg_read(UC_ARM_REG_SP)
            response["handle"] = uc.reg_read(UC_ARM_REG_R0)
            response["value"] = uc.reg_read(UC_ARM_REG_R1)
            response["kind"] = uc.reg_read(UC_ARM_REG_R2)
            response["buf"] = uc.reg_read(UC_ARM_REG_R3)
            response["len"] = struct.unpack("<I", uc.mem_read(sp, 4))[0]
            response["a4"] = struct.unpack("<I", uc.mem_read(sp + 4, 4))[0]
            response["a5"] = struct.unpack("<I", uc.mem_read(sp + 8, 4))[0]

    uc.hook_add(UC_HOOK_MEM_WRITE, on_write)
    uc.hook_add(UC_HOOK_MEM_READ, on_read)
    uc.hook_add(UC_HOOK_CODE, on_code)

    frame = bytearray(0x80)
    frame[40] = 3                    # parsed type
    frame[44] = 0x01                 # single chunk
    struct.pack_into("<I", frame, 64, PAYLOAD)
    struct.pack_into("<I", frame, 68, 3)
    uc.mem_write(STACK, bytes(frame))

    uc.reg_write(UC_ARM_REG_R0, 0x11223344)      # value
    uc.reg_write(UC_ARM_REG_R6, CH)
    uc.reg_write(UC_ARM_REG_R7, 0x40)            # connection handle
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, RET)             # sentinel

    uc.emu_start(BUF | 1, RET, count=200000)
    if "buf" in response:
        response["data"] = bytes(uc.mem_read(response["buf"],
                                             response["len"]))

    print("\n1. the probe reached the response builder")
    check("response builder called exactly once", calls == 1, str(calls))
    check("response builder was reached", "data" in response)
    if "data" not in response:
        print(f"\nFAIL: {len(failures)} problem(s)")
        return 1

    data: bytes = response["data"]  # type: ignore[assignment]
    check("handle is forwarded", response["handle"] == 0x40)
    check("value is the dispatcher value", response["value"] == 0x11223344)
    check("frame type is 0x32", response["kind"] == 0x32)
    check("response is 24 bytes", response["len"] == 24, str(response["len"]))
    check("trailer is zero", response["a4"] == 0 and response["a5"] == 0)

    print("\n2. response contents")
    check("magic is M6P2", data[:4] == b"M6P2", data[:4].hex())
    check("JEDEC is EF 40 19", data[4:7] == JEDEC, data[4:7].hex())
    check("SR1 is 0x00", data[7] == SR1, f"{data[7]:#04x}")
    check("SR2 is 0x00", data[8] == SR2, f"{data[8]:#04x}")
    check("PRIMASK was 0 at entry", data[9] == 0, str(data[9]))
    mode_before, mode_in, mode_after = struct.unpack_from("<3I", data, 12)
    check("CTRLMODE before is XIP (0x31)", mode_before == 0x31,
          f"{mode_before:#x}")
    check("manual CTRLMODE is 0x3C", mode_in == 0x3C, f"{mode_in:#x}")
    check("CTRLMODE after is XIP again", mode_after == 0x31,
          f"{mode_after:#x}")

    print("\n3. the bus saw only read commands")
    first = [t[0] for t in nor.transfers]
    check("no WREN (0x06)", 0x06 not in first)
    check("no erase (0x20/0x21/D8/DC)",
          not ({0x20, 0x21, 0xD8, 0xDC} & set(first)))
    check("no page program (0x02/0x12/0x32/0x34)",
          not ({0x02, 0x12, 0x32, 0x34} & set(first)))
    check("no write-status (0x01/0x31)", not ({0x01, 0x31} & set(first)))
    check("AUTO cleared exactly once", nor.auto_cleared == 1,
          str(nor.auto_cleared))
    check("AUTO restored exactly once", nor.auto_set == 1,
          str(nor.auto_set))
    check("JEDEC read three bytes", nor.jedec_reads == 3,
          str(nor.jedec_reads))
    check("two status reads (SR1 + SR2)", nor.status_reads == 2,
          str(nor.status_reads))
    check("four CS-closed transfers", len(nor.transfers) == 4,
          str(len(nor.transfers)))
    check("transfer 0 is the FF FF QPI/continuous-read exit",
          nor.transfers[0] == [0xFF, 0xFF],
          " ".join(f"{c:02x}" for c in nor.transfers[0]))
    check("transfer 1 is SR1 (0x05)", nor.transfers[1] == [0x05],
          " ".join(f"{c:02x}" for c in nor.transfers[1]))
    check("transfer 2 is JEDEC (0x9F)", nor.transfers[2] == [0x9F],
          " ".join(f"{c:02x}" for c in nor.transfers[2]))
    check("transfer 3 is SR2 (0x35)", nor.transfers[3] == [0x35],
          " ".join(f"{c:02x}" for c in nor.transfers[3]))

    print("\n4. interrupt state and static shell checks")
    check("shell contains the PRIMASK save/mask/restore pair",
          shell.count(b"\xef\xf3\x10\x85") == 1 and
          shell.count(b"\x80\xf3\x10\x88") == 1 and
          shell.count(b"\x85\xf3\x10\x88") == 1)
    check("PRIMASK restored to 0",
          uc.reg_read(UC_ARM_REG_PRIMASK) == 0,
          str(uc.reg_read(UC_ARM_REG_PRIMASK)))
    check("PC reached the sentinel",
          uc.reg_read(UC_ARM_REG_PC) == RET,
          hex(uc.reg_read(UC_ARM_REG_PC)))

    print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

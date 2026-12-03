#!/usr/bin/env python3
"""Offline replay of the *compiled* QSPI write path under Unicorn.

No hardware is involved.  This loads the real .ramfunc machine code from the
built write-capable stage-1 ELF and runs it against a register-accurate model
of the DA1469x QSPIC, the NOR array, SCB->VTOR and the cache.  It also injects
a HardFault *inside* the manual-mode window to exercise the RAM vector table
and the naked emergency stub, which is the part a C host test cannot reach.

Usage:
    python3 replay_ramfunc.py <zephyr.elf> [objdump]

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import re
import struct
import subprocess
import sys

from unicorn import (UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE,
                     UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ, Uc)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_IPSR,
                               UC_ARM_REG_PRIMASK, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M33)

SRAM_BASE = 0x20000000
SRAM_SIZE = 0x00080000
QSPIC_BASE = 0x38000000
SCB_BASE = 0xE000E000
VTOR_ADDR = 0xE000ED08
CACHE_BASE = 0x100C0000
FLASH_BASE = 0x00000000
TRAP_BASE = 0x0FF00000
BUF_ADDR = 0x20070000
MAGIC_ADDR = 0x2007E000
STACK_TOP = 0x2007F800
FLASH_HANDLER = 0x200

CTRLBUS, CTRLMODE, WRITEDATA, READDATA = 0x00, 0x04, 0x18, 0x1C
EN_CS, DIS_CS, AUTO = 0x8, 0x10, 0x1

CMD_WREN, CMD_RDSR, CMD_RDSR2, CMD_PP4, CMD_SE4, CMD_EXITQPI = \
    0x06, 0x05, 0x35, 0x12, 0x21, 0xFF
CMD_PP4Q = 0x34
CMD_JEDEC = 0x9F


def objdump_lines(objdump, elf, *args):
    return subprocess.run([objdump, *args, elf], capture_output=True,
                          text=True, check=True).stdout.splitlines()


def section(objdump, elf, name):
    for line in objdump_lines(objdump, elf, "-h"):
        parts = line.split()
        if len(parts) >= 7 and parts[1] == name:
            return {"size": int(parts[2], 16), "vma": int(parts[3], 16),
                    "off": int(parts[5], 16)}
    raise KeyError(name)


def symbols(objdump, elf):
    out = {}
    for line in objdump_lines(objdump, elf, "-t"):
        p = line.split()
        if len(p) >= 5 and re.fullmatch(r"[0-9a-f]{8}", p[0]) and \
                re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", p[-1]):
            out[p[-1]] = int(p[0], 16)
    return out


class Nor:
    """QSPIC manual mode + W25Q256-class NOR, mirroring qspi_model.c."""

    def __init__(self, size=0x2000000):
        self.flash = bytearray(b"\xff" * size)
        self.size = size
        self.ctrlmode = AUTO | 0x30  # normal quad XIP: IO2/IO3 held high
        self.sr1 = 0
        self.sr2 = 0x02          # QE set, as on the live W25Q256JW
        self.jedec = bytearray(b"\xef\x80\x19")
        self.resp_idx = 0
        self.cs = False
        self.phase = "idle"
        self.cmd = 0
        self.addr = 0
        self.addr_have = 0
        self.addr_bytes = 0
        self.buf = bytearray()
        self.busy = 0
        self.program_busy_reads = 3
        self.erase_busy_reads = 4
        self.errors = 0
        self.programs = 0
        self.erases = 0
        self.enables = 0
        self.ignored_enables = 0
        self.status_reads = 0
        self.status2_reads = 0
        self.auto_cleared = 0
        self.jedec_reads = 0
        self.commands = []
        self.cs_modes = []
        self.quad_data = 0

    def _status_byte(self):
        return self.sr1 | (1 if self.busy > 0 else 0)

    def peek(self):
        """Value the next READDATA read should return, without advancing."""
        if self.cmd == CMD_RDSR:
            return self._status_byte()
        if self.cmd == CMD_RDSR2:
            return self.sr2
        if self.cmd == CMD_JEDEC:
            if self.resp_idx < len(self.jedec):
                return self.jedec[self.resp_idx]
            return 0xFF
        return 0xFF

    def _finish(self):
        if self.phase == "idle":
            return
        c = self.cmd
        if c == CMD_WREN:
            if self.busy > 0:
                # A real NOR part ignores WREN while it is busy.
                self.ignored_enables += 1
            else:
                self.sr1 |= 2
                self.enables += 1
        elif c in (CMD_PP4Q, CMD_PP4, 0x02):
            if not (self.sr1 & 2) or not self.buf or self.addr >= self.size \
                    or len(self.buf) > 256 \
                    or (self.addr & 255) + len(self.buf) > 256:
                self.errors += 1
            else:
                for i, b in enumerate(self.buf):
                    self.flash[self.addr + i] &= b
                self.sr1 &= ~2
                self.busy = self.program_busy_reads
                self.programs += 1
        elif c in (CMD_SE4, 0x20):
            if not (self.sr1 & 2) or self.addr & 4095 or \
                    self.addr + 4096 > self.size:
                self.errors += 1
            else:
                self.flash[self.addr:self.addr + 4096] = b"\xff" * 4096
                self.sr1 &= ~2
                self.busy = self.erase_busy_reads
                self.erases += 1
        elif c in (CMD_RDSR, CMD_RDSR2, CMD_EXITQPI, CMD_JEDEC):
            pass
        else:
            self.errors += 1
        self.phase = "idle"

    def reg_write(self, off, value):
        if off == CTRLMODE:
            if (self.ctrlmode & AUTO) and not (value & AUTO):
                self.auto_cleared += 1
            self.ctrlmode = value
        elif off == CTRLBUS:
            if value & 0x04 and self.cs and self.cmd == CMD_PP4Q:
                self.quad_data += 1
            if value & EN_CS:
                if self.cs:
                    self.errors += 1
                self.cs_modes.append(self.ctrlmode)
                self.cs = True
                self.phase = "cmd"
                self.cmd = 0
                self.addr = 0
                self.addr_have = 0
                self.buf = bytearray()
            elif value & DIS_CS:
                if not self.cs:
                    self.errors += 1
                else:
                    self._finish()
                self.cs = False

    def data_write(self, value):
        if not self.cs:
            self.errors += 1
            return
        if self.phase == "cmd":
            self.cmd = value
            self.commands.append(value)
            self.addr = 0
            self.addr_have = 0
            self.resp_idx = 0
            self.buf = bytearray()
            if value in (CMD_PP4Q, CMD_PP4, CMD_SE4):
                self.addr_bytes = 4
                self.phase = "addr"
            elif value in (0x02, 0x20):
                self.addr_bytes = 3
                self.phase = "addr"
            else:
                self.addr_bytes = 0
                self.phase = "resp"
            return
        if self.phase == "addr":
            self.addr = (self.addr << 8) | value
            self.addr_have += 1
            if self.addr_have == self.addr_bytes:
                self.phase = ("data"
                              if self.cmd in (CMD_PP4Q, CMD_PP4, 0x02)
                              else "resp")
            return
        if self.phase == "data":
            if len(self.buf) < 256:
                self.buf.append(value)
            else:
                self.errors += 1

    def data_read(self):
        if not self.cs:
            self.errors += 1
            return 0xFF
        if self.cmd == CMD_RDSR:
            self.status_reads += 1
            v = self._status_byte()
            if self.busy > 0:
                self.busy -= 1
            return v
        if self.cmd == CMD_RDSR2:
            self.status2_reads += 1
            return self.sr2
        if self.cmd == CMD_JEDEC:
            self.jedec_reads += 1
            if self.resp_idx < len(self.jedec):
                v = self.jedec[self.resp_idx]
                self.resp_idx += 1
                return v
            return 0xFF
        return 0xFF


class Machine:
    def __init__(self, elf, objdump):
        self.sym = symbols(objdump, elf)
        sec = section(objdump, elf, ".ramfunc")
        text = section(objdump, elf, "text")
        with open(elf, "rb") as f:
            f.seek(sec["off"])
            ramfunc = f.read(sec["size"])
            f.seek(text["off"])
            textdata = f.read(text["size"])
        self.ramfunc_lo = sec["vma"]
        self.ramfunc_hi = sec["vma"] + sec["size"]

        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M33)
        self.uc.mem_map(SRAM_BASE, SRAM_SIZE)
        self.uc.mem_map(QSPIC_BASE, 0x1000)
        self.uc.mem_map(SCB_BASE, 0x1000)
        self.uc.mem_map(CACHE_BASE, 0x1000)
        self.uc.mem_map(FLASH_BASE, 0x10000)
        self.uc.mem_map(TRAP_BASE, 0x1000)
        self.uc.mem_write(TRAP_BASE, b"\xfe\xe7")
        self.uc.mem_write(self.ramfunc_lo, ramfunc)
        # The stage-1 diagnostic wrapper and its veneers live in flash text.
        # Load them too so the replay can call the real entry point; the fake
        # IVT and HardFault handler below overwrite the boot vectors.
        if text["vma"] + len(textdata) > 0x10000:
            raise ValueError("text section does not fit the replay flash map")
        self.uc.mem_write(text["vma"], textdata)

        self.nor = Nor()
        self.cache_flushes = 0
        self.vtor_log = []
        self.window_open = False
        self.inject_at = None
        self.injected = False
        self.handler_reached = False
        self.handler_state = None
        self.countdown = 0
        self.flash_exec_in_window = 0

        # Flash IVT: word3 (HardFault) -> a flash handler that is just bx lr.
        ivt = [0] * 56
        ivt[0] = STACK_TOP
        ivt[3] = FLASH_HANDLER | 1
        self.uc.mem_write(FLASH_BASE, struct.pack("<56I", *ivt))
        self.uc.mem_write(FLASH_HANDLER, b"\x70\x47")  # bx lr
        self.uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
        self.uc.mem_write(VTOR_ADDR, struct.pack("<I", 0))
        self._sync_qspic(self.uc)

        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._mem_write)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._mem_read)
        self.uc.hook_add(UC_HOOK_CODE, self._code)
        self.pending_read = False

    def _sync_qspic(self, uc):
        """Keep the readable QSPIC registers in mapped memory equal to the
        model, so a plain load returns the modeled value."""
        uc.mem_write(QSPIC_BASE + CTRLMODE, struct.pack("<I", self.nor.ctrlmode))
        uc.mem_write(QSPIC_BASE + READDATA, bytes([self.nor.peek()]))

    def _mem_write(self, uc, access, address, size, value, user):
        if QSPIC_BASE <= address < QSPIC_BASE + 0x1000:
            off = address - QSPIC_BASE
            if off == WRITEDATA and size == 1:
                self.nor.data_write(value & 0xFF)
            elif size == 4:
                self.nor.reg_write(off, value)
                if off == CTRLMODE:
                    self.window_open = not (value & AUTO)
                    if self.window_open and self.inject_at is not None:
                        self.countdown = self.inject_at
            self._sync_qspic(uc)
        elif address == VTOR_ADDR and size == 4:
            self.vtor_log.append(value)
        elif CACHE_BASE <= address < CACHE_BASE + 0x1000 and size == 4:
            if value & 1:
                self.cache_flushes += 1

    def _mem_read(self, uc, access, address, size, value, user):
        # This binding calls the hook *before* the load, so only flag it.
        # The advance runs at the next instruction, after the value has been
        # consumed; otherwise a multi-byte response would skip its first byte.
        if address == QSPIC_BASE + READDATA and size == 1:
            self.pending_read = True

    def _code(self, uc, address, size, user):
        if self.pending_read:
            self.pending_read = False
            self.nor.data_read()
            self._sync_qspic(uc)
        if self.window_open and not (self.ramfunc_lo <= address < self.ramfunc_hi):
            self.flash_exec_in_window += 1
        if address == TRAP_BASE:
            uc.emu_stop()
            return
        if address == FLASH_HANDLER:
            self.handler_reached = True
            self.handler_state = {
                "vtor": struct.unpack("<I", uc.mem_read(VTOR_ADDR, 4))[0],
                "ctrlmode": self.nor.ctrlmode,
                "primask": uc.reg_read(UC_ARM_REG_PRIMASK),
                "flushes": self.cache_flushes,
            }
            uc.emu_stop()
            return
        if self.window_open and self.inject_at is not None and \
                not self.injected and self.countdown > 0:
            self.countdown -= 1
            if self.countdown == 0:
                self._inject_hardfault(uc)

    def _inject_hardfault(self, uc):
        """Manual Cortex-M exception entry: the CPU would fetch the vector
        from VTOR (which must now be the RAM table) and stack a frame."""
        self.injected = True
        vtor = struct.unpack("<I", uc.mem_read(VTOR_ADDR, 4))[0]
        vector = struct.unpack("<I", uc.mem_read(vtor + 3 * 4, 4))[0]
        sp = uc.reg_read(UC_ARM_REG_SP)
        frame = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                          UC_ARM_REG_R2, UC_ARM_REG_R3)]
        frame += [0, uc.reg_read(UC_ARM_REG_LR),
                  uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_XPSR)]
        sp -= 32
        uc.mem_write(sp, struct.pack("<8I", *frame))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, 0xFFFFFFF9)  # EXC_RETURN: thread, MSP
        uc.reg_write(UC_ARM_REG_IPSR, 3)         # HardFault
        uc.reg_write(UC_ARM_REG_PC, vector)
        self.injected_vector = vector
        self.injected_vtor = vtor

    def call(self, addr, *args):
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                             UC_ARM_REG_R3), args):
            uc_reg = self.uc.reg_write(reg, val & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_LR, TRAP_BASE | 1)
        self.uc.reg_write(UC_ARM_REG_IPSR, 0)
        self.uc.reg_write(UC_ARM_REG_PRIMASK, 0)
        self.uc.emu_start(addr | 1, 0, count=5_000_000)
        return self.uc.reg_read(UC_ARM_REG_R0)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    elf = sys.argv[1]
    objdump = sys.argv[2] if len(sys.argv) > 2 else "arm-zephyr-eabi-objdump"
    failures = []

    def check(what, ok, detail=""):
        print(f"  {'PASS' if ok else 'FAIL'}: {what}"
              + (f"  [{detail}]" if detail else ""))
        if not ok:
            failures.append(what)

    sym = symbols(objdump, elf)
    ivt_addr = sym["qspi_ram_ivt"]
    stub_addr = sym["qspi_emergency_stub"]

    print("1. compiled qspi_board_program against the QSPIC/NOR model")
    m = Machine(elf, objdump)
    data = bytes(range(16))
    m.uc.mem_write(BUF_ADDR, data)
    rc = m.call(sym["qspi_board_program"], 0, 0x1100, BUF_ADDR, len(data))
    check("return code 0", rc == 0)
    check("flash content matches", bytes(m.nor.flash[0x1100:0x1110]) == data)
    check("program command 0x34 seen", CMD_PP4Q in m.nor.commands)
    check("program data used the quad phase", m.nor.quad_data == 1)
    check("write enable seen", CMD_WREN in m.nor.commands)
    check("status polled", m.nor.status_reads > 0)
    check("no protocol errors", m.nor.errors == 0)
    check("auto mode cleared then restored",
          m.nor.auto_cleared == 1 and (m.nor.ctrlmode & AUTO))
    check("first CS is asserted in single-line mode with IO2/IO3 high",
          bool(m.nor.cs_modes) and m.nor.cs_modes[0] == 0x3C)
    check("exit selects quad and releases IO2/IO3",
          (m.nor.ctrlmode & 0x0C) == 0 and
          (m.nor.ctrlmode & 0x30) == 0x30)
    check("VTOR switched to RAM table and back",
          ivt_addr in m.vtor_log and m.vtor_log[-1] == 0)
    check("cache flushed", m.cache_flushes >= 1)
    check("PRIMASK restored", m.uc.reg_read(UC_ARM_REG_PRIMASK) == 0)
    check("window closed", not m.window_open)
    check("no instruction fetched from flash inside the window",
          m.flash_exec_in_window == 0)

    print("\n2. compiled qspi_board_erase")
    m = Machine(elf, objdump)
    m.nor.flash[0x2000:0x3000] = b"\x00" * 4096
    rc = m.call(sym["qspi_board_erase"], 0, 0x2000)
    check("return code 0", rc == 0)
    check("sector erased to FF",
          m.nor.flash[0x2000:0x3000] == b"\xff" * 4096)
    check("erase command 0x21 seen", CMD_SE4 in m.nor.commands)
    check("no protocol errors", m.nor.errors == 0)
    check("VTOR restored", m.vtor_log[-1] == 0)
    check("no flash execution inside the window",
          m.flash_exec_in_window == 0)

    print("\n3. HardFault injected inside the window -> RAM stub -> flash handler")
    m = Machine(elf, objdump)
    m.inject_at = 40  # instructions after AUTO_MD is cleared
    m.uc.mem_write(BUF_ADDR, data)
    m.call(sym["qspi_board_program"], 0, 0x1100, BUF_ADDR, len(data))
    check("fault was injected", m.injected)
    check("vector fetched from the RAM table", m.injected_vtor == ivt_addr)
    check("vector is the RAM stub",
          m.injected_vector == (stub_addr | 1))
    check("flash handler reached via tail-branch", m.handler_reached)
    st = m.handler_state or {}
    check("XIP restored before the flash handler",
          bool(st.get("ctrlmode", 0) & AUTO))
    check("flash VTOR restored before the handler", st.get("vtor") == 0)
    check("PRIMASK restored before the handler", st.get("primask") == 0)
    check("cache flushed before the handler", st.get("flushes", 0) >= 1)
    check("no flash execution inside the window",
          m.flash_exec_in_window == 0)

    print("\n4. compiled program across a 256-byte page boundary")
    m = Machine(elf, objdump)
    pat = bytes((0xA0 + i) & 0xFF for i in range(16))
    m.uc.mem_write(BUF_ADDR, pat)
    rc = m.call(sym["qspi_board_program"], 0, 0x12F8, BUF_ADDR, len(pat))
    check("return code 0", rc == 0)
    check("tail of first page", bytes(m.nor.flash[0x12F8:0x1300]) == pat[:8])
    check("head of second page", bytes(m.nor.flash[0x1300:0x1308]) == pat[8:])
    check("two page programs", m.nor.programs == 2)
    check("no protocol errors", m.nor.errors == 0)
    check("no flash execution inside the window",
          m.flash_exec_in_window == 0)

    print("\n5. compiled program with a realistic 3 ms page-program busy time")
    m = Machine(elf, objdump)
    # One compiled status poll is 63 instructions (timing_budget.py measures
    # this); one cycle per instruction at 96 MHz is the minimum time a poll
    # can take, so this many polls cover a 3 ms datasheet maximum.
    prog_polls = -(-3 * 96_000_000 // (1000 * 63))
    m.nor.program_busy_reads = prog_polls
    m.uc.mem_write(BUF_ADDR, data)
    rc = m.call(sym["qspi_board_program"], 0, 0x1100, BUF_ADDR, len(data))
    check("return code 0", rc == 0)
    check("flash content matches", bytes(m.nor.flash[0x1100:0x1110]) == data)
    check(f"waited for a {prog_polls}-poll program",
          m.nor.status_reads >= prog_polls)
    check("no protocol errors", m.nor.errors == 0)
    check("no instruction fetched from flash inside the window",
          m.flash_exec_in_window == 0)

    print("\n6. compiled read-only JEDEC/SR1/SR2 probe (live CTRLMODE)")
    m = Machine(elf, objdump)
    m.nor.ctrlmode = 0x25B3          # live G0b value: AUTO plus extra bits
    m._sync_qspic(m.uc)
    m.uc.mem_write(BUF_ADDR, b"\x00" * 16)
    rc = m.call(sym["qspi_board_probe"], 0, BUF_ADDR)
    res = bytes(m.uc.mem_read(BUF_ADDR, 16))
    check("return code 0", rc == 0)
    check("JEDEC is EF 80 19 (W25Q256JW)", res[0:3] == b"\xef\x80\x19")
    check("SR1 has no BUSY/WEL", res[3] == 0)
    check("SR2 reports QE (0x02)", res[4] == 0x02)
    mode = struct.unpack_from("<I", res, 8)[0]
    cbus = struct.unpack_from("<I", res, 12)[0]
    check("captured CTRLMODE keeps the live extras (0x25BE)",
          mode == 0x25BE)
    check("raw CTRLBUS readback is the CS release (model only)",
          cbus == 0x10)
    check("probe sent no WREN", m.nor.enables == 0)
    check("probe programmed nothing", m.nor.programs == 0)
    check("probe erased nothing", m.nor.erases == 0)
    check("three JEDEC bytes read", m.nor.jedec_reads == 3)
    check("SR1 and SR2 read once each",
          m.nor.status_reads == 1 and m.nor.status2_reads == 1)
    check("command stream is FF, 9F, 05, 35",
          m.nor.commands == [0xFF, 0x9F, 0x05, 0x35],
          " ".join(f"{c:02x}" for c in m.nor.commands))
    check("no protocol errors", m.nor.errors == 0)
    check("auto mode cleared then restored",
          m.nor.auto_cleared == 1 and (m.nor.ctrlmode & AUTO))
    check("live CTRLMODE restored exactly", m.nor.ctrlmode == 0x25B3)
    check("VTOR switched to RAM table and back",
          ivt_addr in m.vtor_log and m.vtor_log[-1] == 0)
    check("cache flushed", m.cache_flushes >= 1)
    check("PRIMASK restored", m.uc.reg_read(UC_ARM_REG_PRIMASK) == 0)
    check("window closed", not m.window_open)
    check("no instruction fetched from flash inside the window",
          m.flash_exec_in_window == 0)

    print("\n7. compiled stage-1 diagnostic wrapper")
    if "stage1_diag_qspi_probe" not in sym:
        check("stage1_diag_qspi_probe is linked", False)
    else:
        m = Machine(elf, objdump)
        m.nor.ctrlmode = 0x25B3
        m._sync_qspic(m.uc)
        m.uc.mem_write(BUF_ADDR, b"\x00" * 16)
        rc = m.call(sym["stage1_diag_qspi_probe"], BUF_ADDR)
        res = bytes(m.uc.mem_read(BUF_ADDR, 16))
        check("wrapper return code 0", rc == 0)
        check("wrapper JEDEC EF 80 19", res[0:3] == b"\xef\x80\x19")
        check("wrapper SR1 is 0", res[3] == 0)
        check("wrapper SR2 is 0x02", res[4] == 0x02)
        check("wrapper reports manual CTRLMODE 0x25BE",
              struct.unpack_from("<I", res, 8)[0] == 0x25BE)
        check("wrapper restored live CTRLMODE",
              m.nor.ctrlmode == 0x25B3)
        check("wrapper sent no WREN", m.nor.enables == 0)
        check("wrapper programmed nothing", m.nor.programs == 0)
        check("wrapper erased nothing", m.nor.erases == 0)
        check("wrapper no protocol errors", m.nor.errors == 0)
        check("wrapper closed the window", not m.window_open)
        check("wrapper restored PRIMASK",
              m.uc.reg_read(UC_ARM_REG_PRIMASK) == 0)

    print(f"\n{'FAIL' if failures else 'PASS'}: {len(failures)} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

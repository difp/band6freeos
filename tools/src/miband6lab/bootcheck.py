"""Boot-contract check for a candidate Mi Band 6 image.

An image is only worth flashing if the DA1469x booter can start it.  The ROM
does not know anything about Zephyr or RebbleOS: it reads the ``Qq`` header,
maps the payload at the IVT offset and jumps to the address in the reset
vector.  If the first two words are wrong, the band ends up in a reset loop.

This module checks exactly that, plus the framing the DFU updater enforces:

* the ``Qq`` header parses, the payload fits the file and the CRC32 matches;
* ``ivt_offset + payload_size`` fits one firmware slot (``0x2FE000``);
* word 0 is a plausible initial stack pointer (in SRAM, 8-byte aligned);
* word 1 is a Thumb reset handler inside the payload (base-0) or inside the
  QSPI window (XIP build);
* every non-zero exception vector is a Thumb address.

It is a sanity check, not a proof: it cannot tell whether the code itself is
correct, only that the image has the shape the booter expects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct

from .da1469x import parse_image_header
from .huami import crc32

SRAM_BASE = 0x2000_0000
SRAM_SIZE = 512 * 1024
SRAM_END = SRAM_BASE + SRAM_SIZE
QSPI_WINDOW = 0x1600_0000
FLASH_SIZE = 32 * 1024 * 1024
SLOT_SIZE = 0x2FE000
VECTOR_COUNT = 16
VECTOR_TABLE_BYTES = VECTOR_COUNT * 4


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class BootReport:
    checks: list[Check] = field(default_factory=list)
    model: str = "unknown"
    payload_size: int = 0
    entry: int = 0
    stack: int = 0

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks if not check.ok]


def check_boot(data: bytes, slot_size: int = SLOT_SIZE) -> BootReport:
    report = BootReport()

    def add(name: str, ok: bool, detail: str) -> bool:
        report.checks.append(Check(name, ok, detail))
        return ok

    header = parse_image_header(data, 0)
    if not add("container", header is not None, "Qq image header at offset 0"):
        return report
    assert header is not None

    offset = header.payload_offset
    if not add("payload", offset is not None and offset + header.size <= len(data),
               f"payload offset {offset}, size {header.size}, file {len(data)}"):
        return report
    assert offset is not None
    report.payload_size = header.size

    payload = data[offset:offset + header.size]
    add("crc32", header.crc_ok is True,
        f"stored 0x{header.crc_stored:08x}, calculated "
        f"0x{(header.crc_calculated if header.crc_calculated is not None else crc32(payload)):08x}")

    add("slot", offset + header.size <= slot_size,
        f"ivt 0x{offset:x} + payload 0x{header.size:x} = "
        f"0x{offset + header.size:x} (limit 0x{slot_size:x})")

    if not add("vectors", len(payload) >= VECTOR_TABLE_BYTES,
               f"need {VECTOR_TABLE_BYTES} bytes, have {len(payload)}"):
        return report

    stack, entry = struct.unpack_from("<II", payload, 0)
    report.stack = stack
    report.entry = entry

    add("stack", SRAM_BASE <= stack < SRAM_END and stack % 8 == 0,
        f"initial SP 0x{stack:08x} (SRAM 0x{SRAM_BASE:08x}..0x{SRAM_END:08x}, 8-byte aligned)")

    if entry & 1 == 0:
        add("entry", False, f"reset vector 0x{entry:08x} has the Thumb bit clear")
        return report

    target = entry & ~1
    if target < header.size:
        report.model = "base-0"
        ok = True
        detail = f"reset 0x{entry:08x} -> 0x{target:x}, inside the base-0 payload"
    elif QSPI_WINDOW <= target < QSPI_WINDOW + FLASH_SIZE:
        report.model = "xip"
        ok = True
        detail = f"reset 0x{entry:08x} -> 0x{target:08x}, inside the QSPI window"
    else:
        ok = False
        detail = (f"reset 0x{entry:08x} -> 0x{target:08x} is neither inside the "
                  f"payload (base-0) nor in 0x{QSPI_WINDOW:08x}..0x{QSPI_WINDOW + FLASH_SIZE:08x}")
    add("entry", ok, detail)

    bad = []
    for index in range(1, VECTOR_COUNT):
        value = struct.unpack_from("<I", payload, index * 4)[0]
        if value and value & 1 == 0:
            bad.append(f"[{index}]=0x{value:08x}")
    add("thumb", not bad, "non-zero vectors are Thumb addresses" if not bad
        else "even address in " + ", ".join(bad))

    return report


def format_report(report: BootReport) -> str:
    lines = [f"model:  {report.model}"]
    if report.payload_size:
        lines.append(f"payload: 0x{report.payload_size:x} bytes")
    if report.stack:
        lines.append(f"stack:   0x{report.stack:08x}")
    if report.entry:
        lines.append(f"entry:   0x{report.entry:08x}")
    lines.append("")
    for check in report.checks:
        mark = "ok  " if check.ok else "FAIL"
        lines.append(f"  {mark}  {check.name:<9} {check.detail}")
    lines.append("")
    lines.append("boot contract: " + ("PASS" if report.ok else "FAIL"))
    return "\n".join(lines)

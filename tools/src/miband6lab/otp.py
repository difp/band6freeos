"""DA1469x OTP configuration-script inspection.

The OTP is 4 KB. The configuration script lives at offset 0xC00 and is a list of
32-bit words. This parser is intentionally tolerant: it reports what it can
recognize and never writes anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct


OTP_SIZE = 0x1000
CONFIG_SCRIPT_OFFSET = 0xC00
SECURE_BOOT_REG = 0x500000CC

START = 0xA5A5A5A5
STOP = 0x00000000

SECURE_BOOT = 1 << 0
FORCE_DEBUGGER_OFF = 1 << 1
FORCE_CMAC_DEBUGGER_OFF = 1 << 2


@dataclass
class ConfigCommand:
    offset: int
    kind: str
    address: int | None = None
    value: int | None = None
    note: str = ""


@dataclass
class OtpReport:
    size: int
    config_offset: int
    commands: list[ConfigCommand] = field(default_factory=list)
    secure_boot_reg_value: int | None = None
    secure_boot: bool | None = None
    force_debugger_off: bool | None = None
    force_cmac_debugger_off: bool | None = None
    dev_mode_disabled: bool = False
    product_header_address: int | None = None
    notes: list[str] = field(default_factory=list)


def _words(data: bytes, offset: int, limit: int = 256) -> list[int]:
    count = min(limit, (len(data) - offset) // 4)
    return list(struct.unpack_from(f"<{count}I", data, offset))


def parse_otp(data: bytes) -> OtpReport:
    report = OtpReport(size=len(data), config_offset=CONFIG_SCRIPT_OFFSET)
    if len(data) < CONFIG_SCRIPT_OFFSET + 4:
        report.notes.append("OTP dump is shorter than the configuration-script offset")
        return report

    words = _words(data, CONFIG_SCRIPT_OFFSET)
    if not words or words[0] != START:
        report.notes.append("configuration script does not start with 0xA5A5A5A5")
        # Still scan for a SECURE_BOOT_REG write anywhere in the dump.
        _scan_secure_boot_reg(data, report)
        return report

    i = 1
    while i < len(words):
        word = words[i]
        offset = i * 4
        if word == STOP:
            report.commands.append(ConfigCommand(offset, "stop"))
            break
        if word == 0xFFFFFFFF:
            report.commands.append(ConfigCommand(offset, "padding", note="0xFFFFFFFF"))
            break
        if (word & 0xFF000000) == 0x70000000:
            report.dev_mode_disabled = True
            report.commands.append(ConfigCommand(offset, "dev_mode_disable", value=word))
            i += 1
            continue
        if (word & 0xFF000000) == 0x80000000:
            report.commands.append(
                ConfigCommand(offset, "uart_stx_timeout", value=word & 0x00FFFFFF)
            )
            i += 1
            continue
        if (word & 0xF0000000) == 0x60000000:
            report.product_header_address = word & 0x0FFFFFFF
            report.commands.append(
                ConfigCommand(offset, "product_header", address=report.product_header_address)
            )
            i += 1
            continue
        if (word & 0xFFFF0000) == 0x90000000:
            count = (word >> 8) & 0xFF
            index = word & 0xFF
            report.commands.append(
                ConfigCommand(offset, "trim", value=index, note=f"{count} words")
            )
            i += 1 + count
            continue

        # Register write: address followed by value.
        if i + 1 >= len(words):
            report.commands.append(ConfigCommand(offset, "truncated"))
            break
        value = words[i + 1]
        command = ConfigCommand(offset, "register_write", address=word, value=value)
        if word == SECURE_BOOT_REG:
            report.secure_boot_reg_value = value
            report.secure_boot = bool(value & SECURE_BOOT)
            report.force_debugger_off = bool(value & FORCE_DEBUGGER_OFF)
            report.force_cmac_debugger_off = bool(value & FORCE_CMAC_DEBUGGER_OFF)
            command.note = "SECURE_BOOT_REG"
        report.commands.append(command)
        i += 2

    if report.secure_boot_reg_value is None:
        _scan_secure_boot_reg(data, report)
    if report.secure_boot_reg_value is None:
        report.notes.append("no SECURE_BOOT_REG write found; OTP may be blank or use another layout")
    return report


def _scan_secure_boot_reg(data: bytes, report: OtpReport) -> None:
    needle = struct.pack("<I", SECURE_BOOT_REG)
    pos = data.find(needle)
    while pos >= 0:
        if pos + 8 <= len(data):
            value = struct.unpack_from("<I", data, pos + 4)[0]
            report.secure_boot_reg_value = value
            report.secure_boot = bool(value & SECURE_BOOT)
            report.force_debugger_off = bool(value & FORCE_DEBUGGER_OFF)
            report.force_cmac_debugger_off = bool(value & FORCE_CMAC_DEBUGGER_OFF)
            report.notes.append(f"SECURE_BOOT_REG write found by scan at OTP+0x{pos:x}")
            return
        pos = data.find(needle, pos + 1)


def format_report(report: OtpReport) -> str:
    lines = [
        f"OTP: {report.size} bytes, config script at 0x{report.config_offset:x}",
    ]
    if report.secure_boot_reg_value is not None:
        value = report.secure_boot_reg_value
        lines.append(f"SECURE_BOOT_REG: 0x{value:08x}")
        lines.append(f"  SECURE_BOOT:              {bool(value & SECURE_BOOT)}")
        lines.append(f"  FORCE_DEBUGGER_OFF:       {bool(value & FORCE_DEBUGGER_OFF)}")
        lines.append(f"  FORCE_CMAC_DEBUGGER_OFF:  {bool(value & FORCE_CMAC_DEBUGGER_OFF)}")
    lines.append(f"development mode disabled: {report.dev_mode_disabled}")
    if report.product_header_address is not None:
        lines.append(f"product header address: 0x{report.product_header_address:x}")
    if report.commands:
        lines.append("commands:")
        for command in report.commands:
            detail = ""
            if command.address is not None:
                detail += f" addr=0x{command.address:x}"
            if command.value is not None:
                detail += f" value=0x{command.value:x}"
            if command.note:
                detail += f" ({command.note})"
            lines.append(f"  +0x{command.offset:03x} {command.kind}{detail}")
    for note in report.notes:
        lines.append(f"note: {note}")
    return "\n".join(lines)

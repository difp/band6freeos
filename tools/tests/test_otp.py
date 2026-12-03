"""Tests for the DA1469x OTP configuration-script parser."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.otp import (  # noqa: E402
    CONFIG_SCRIPT_OFFSET,
    FORCE_CMAC_DEBUGGER_OFF,
    FORCE_DEBUGGER_OFF,
    OTP_SIZE,
    SECURE_BOOT,
    SECURE_BOOT_REG,
    parse_otp,
)


def make_otp(words: list[int], start: int = CONFIG_SCRIPT_OFFSET) -> bytes:
    data = bytearray(OTP_SIZE)
    raw = b"".join(struct.pack("<I", word) for word in words)
    data[start : start + len(raw)] = raw
    return bytes(data)


class OtpTests(unittest.TestCase):
    def test_full_configuration_script(self) -> None:
        value = SECURE_BOOT | FORCE_DEBUGGER_OFF
        data = make_otp(
            [
                0xA5A5A5A5,
                SECURE_BOOT_REG,
                value,
                0x70000001,
                0x80000010,
                0x60001000,
                0x00000000,
            ]
        )
        report = parse_otp(data)
        self.assertEqual(report.secure_boot_reg_value, value)
        self.assertTrue(report.secure_boot)
        self.assertTrue(report.force_debugger_off)
        self.assertFalse(report.force_cmac_debugger_off)
        self.assertTrue(report.dev_mode_disabled)
        self.assertEqual(report.product_header_address, 0x1000)
        self.assertEqual(report.commands[-1].kind, "stop")

    def test_insecure_configuration(self) -> None:
        data = make_otp([0xA5A5A5A5, SECURE_BOOT_REG, 0, 0])
        report = parse_otp(data)
        self.assertFalse(report.secure_boot)
        self.assertFalse(report.force_debugger_off)

    def test_cmac_debugger_bit(self) -> None:
        data = make_otp([0xA5A5A5A5, SECURE_BOOT_REG, FORCE_CMAC_DEBUGGER_OFF, 0])
        report = parse_otp(data)
        self.assertFalse(report.force_debugger_off)
        self.assertTrue(report.force_cmac_debugger_off)

    def test_blank_otp(self) -> None:
        report = parse_otp(bytes(OTP_SIZE))
        self.assertIsNone(report.secure_boot)
        self.assertTrue(any("does not start" in note for note in report.notes))

    def test_fallback_scan_when_script_offset_is_empty(self) -> None:
        data = bytearray(OTP_SIZE)
        raw = struct.pack("<II", SECURE_BOOT_REG, SECURE_BOOT | FORCE_DEBUGGER_OFF)
        data[0x800 : 0x800 + len(raw)] = raw
        report = parse_otp(bytes(data))
        self.assertTrue(report.secure_boot)
        self.assertTrue(report.force_debugger_off)
        self.assertTrue(any("found by scan" in note for note in report.notes))

    def test_short_dump_is_safe(self) -> None:
        report = parse_otp(b"\x00" * 16)
        self.assertIsNone(report.secure_boot)
        self.assertTrue(report.notes)


if __name__ == "__main__":
    unittest.main()

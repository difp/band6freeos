"""Tests for the boot-contract check."""

from __future__ import annotations

import struct
import unittest

from miband6lab import bootcheck, image


def _payload(stack: int = 0x2004_0000, entry: int = 0x101, size: int = 0x200) -> bytes:
    body = bytearray(size)
    struct.pack_into("<II", body, 0, stack, entry)
    return bytes(body)


def _image(payload: bytes) -> bytes:
    return bytes(image.build_image(payload, version="0.1.0.0").data)


class BootCheckTests(unittest.TestCase):
    def test_base0_image_passes(self) -> None:
        report = bootcheck.check_boot(_image(_payload()))
        self.assertTrue(report.ok, report.failures)
        self.assertEqual(report.model, "base-0")
        self.assertEqual(report.stack, 0x2004_0000)
        self.assertEqual(report.entry, 0x101)

    def test_xip_image_passes(self) -> None:
        report = bootcheck.check_boot(_image(_payload(entry=0x1601_0101)))
        self.assertTrue(report.ok, report.failures)
        self.assertEqual(report.model, "xip")

    def test_stack_outside_sram_fails(self) -> None:
        report = bootcheck.check_boot(_image(_payload(stack=0x1000_0000)))
        self.assertFalse(report.ok)
        self.assertIn("stack", [check.name for check in report.failures])

    def test_unaligned_stack_fails(self) -> None:
        report = bootcheck.check_boot(_image(_payload(stack=0x2004_0004)))
        self.assertFalse(report.ok)
        self.assertIn("stack", [check.name for check in report.failures])

    def test_even_reset_vector_fails(self) -> None:
        report = bootcheck.check_boot(_image(_payload(entry=0x100)))
        self.assertFalse(report.ok)
        self.assertIn("entry", [check.name for check in report.failures])

    def test_reset_outside_image_fails(self) -> None:
        report = bootcheck.check_boot(_image(_payload(entry=0x3000_0001)))
        self.assertFalse(report.ok)
        self.assertIn("entry", [check.name for check in report.failures])

    def test_thumb_bit_on_exception_vector_fails(self) -> None:
        payload = bytearray(_payload())
        struct.pack_into("<I", payload, 8, 0x200)
        report = bootcheck.check_boot(_image(bytes(payload)))
        self.assertFalse(report.ok)
        self.assertIn("thumb", [check.name for check in report.failures])

    def test_broken_crc_fails(self) -> None:
        data = bytearray(_image(_payload()))
        data[-1] ^= 0xFF
        report = bootcheck.check_boot(bytes(data))
        self.assertFalse(report.ok)
        self.assertIn("crc32", [check.name for check in report.failures])

    def test_image_too_big_for_slot_fails(self) -> None:
        payload = _payload(size=bootcheck.SLOT_SIZE)
        report = bootcheck.check_boot(_image(payload))
        self.assertFalse(report.ok)
        self.assertIn("slot", [check.name for check in report.failures])

    def test_not_a_qq_image_fails(self) -> None:
        report = bootcheck.check_boot(b"\x00" * 0x400)
        self.assertFalse(report.ok)
        self.assertEqual(report.model, "unknown")
        self.assertIn("container", [check.name for check in report.failures])

    def test_report_renders(self) -> None:
        text = bootcheck.format_report(bootcheck.check_boot(_image(_payload())))
        self.assertIn("boot contract: PASS", text)
        self.assertIn("model:  base-0", text)


if __name__ == "__main__":
    unittest.main()

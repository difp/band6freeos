"""Tests for the pure Huami 2020 DFU protocol helpers."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab import dfu  # noqa: E402
from miband6lab.huami import crc16_ccitt_false  # noqa: E402


class DfuCommandTests(unittest.TestCase):
    def test_request_parameters(self) -> None:
        self.assertEqual(dfu.build_request_parameters(), b"\xd0")

    def test_firmware_info_layout(self) -> None:
        packet = dfu.build_firmware_info(
            size=0x12345678,
            crc32_value=0xDEADBEEF,
            chunk_size=0x1000,
            fw_type=dfu.FW_TYPE_FIRMWARE,
        )
        self.assertEqual(len(packet), 19)
        self.assertEqual(packet[0], dfu.CMD_SEND_FIRMWARE_INFO)
        self.assertEqual(packet[1], dfu.FW_TYPE_FIRMWARE)
        self.assertEqual(struct.unpack_from("<I", packet, 2)[0], 0x12345678)
        self.assertEqual(struct.unpack_from("<I", packet, 6)[0], 0xDEADBEEF)
        self.assertEqual(struct.unpack_from("<H", packet, 10)[0], 0x1000)
        self.assertEqual(packet[12], 0)  # mode
        self.assertEqual(packet[13], 0)  # index
        self.assertEqual(packet[14], 1)  # count
        self.assertEqual(struct.unpack_from("<I", packet, 15)[0], 0x12345678)

    def test_start_transfer(self) -> None:
        self.assertEqual(dfu.build_start_transfer(), b"\xd3\x01")

    def test_checksum(self) -> None:
        data = b"0123456789"
        packet = dfu.build_checksum(data)
        self.assertEqual(packet[0], dfu.CMD_FIRMWARE_CHECKSUM)
        self.assertEqual(
            struct.unpack_from("<H", packet, 1)[0],
            crc16_ccitt_false(data),
        )

    def test_complete_and_finalize(self) -> None:
        self.assertEqual(dfu.build_complete_transfer(), b"\xd5")
        self.assertEqual(dfu.build_finalize_update(), b"\xd6")
        self.assertEqual(dfu.build_reboot(), b"\x05")


class DfuNotificationTests(unittest.TestCase):
    def test_parameters_reply(self) -> None:
        note = dfu.parse_notification(b"\x10\xd0\x01\x00\x00\x10")
        assert note is not None
        self.assertTrue(note.success)
        self.assertEqual(note.chunk_size, 0x1000)

    def test_info_success(self) -> None:
        note = dfu.parse_notification(b"\x10\xd2\x01")
        assert note is not None
        self.assertTrue(note.success)
        self.assertEqual(note.command, dfu.CMD_SEND_FIRMWARE_INFO)

    def test_info_failure(self) -> None:
        note = dfu.parse_notification(b"\x10\xd2\x22")
        assert note is not None
        self.assertFalse(note.success)
        self.assertEqual(note.status, 0x22)

    def test_progress_offset(self) -> None:
        note = dfu.parse_notification(b"\x10\xd4\x00\x10\x00\x00")
        assert note is not None
        self.assertTrue(note.is_progress)
        self.assertTrue(note.success)
        self.assertEqual(note.offset, 0x1000)

    def test_checksum_request(self) -> None:
        note = dfu.parse_notification(b"\x10\x03\x01")
        assert note is not None
        self.assertTrue(note.is_checksum_request)

    def test_non_dfu_frame(self) -> None:
        self.assertIsNone(dfu.parse_notification(b"\x01\x02\x03"))
        self.assertIsNone(dfu.parse_notification(b"\x10"))
        self.assertIsNone(dfu.parse_notification(b"\x10\xd0"))

    def test_describe(self) -> None:
        note = dfu.parse_notification(b"\x10\xd4\x00\x10\x00\x00")
        assert note is not None
        self.assertIn("cmd=0xd4", note.describe())
        self.assertIn("offset=4096", note.describe())


class DataPumpTests(unittest.TestCase):
    def test_blocks_and_packets(self) -> None:
        data = bytes(range(256)) * 20  # 5120 bytes
        pump = dfu.DataPump(data, chunk_size=0x1000, packet_size=20)
        first = pump.block(0)
        assert first is not None
        self.assertEqual(first.offset, 0)
        self.assertEqual(first.length, 0x1000)
        self.assertEqual(len(first.packets), 205)
        self.assertEqual(first.packets[0], data[:20])
        self.assertEqual(len(first.packets[-1]), 0x1000 % 20)

        last = pump.block(0x1000)
        assert last is not None
        self.assertEqual(last.length, len(data) - 0x1000)
        self.assertEqual(b"".join(last.packets), data[0x1000:])

    def test_no_block_past_end(self) -> None:
        pump = dfu.DataPump(b"1234", chunk_size=16, packet_size=4)
        self.assertIsNone(pump.block(4))
        self.assertIsNone(pump.block(-1))

    def test_invalid_sizes(self) -> None:
        with self.assertRaises(ValueError):
            dfu.DataPump(b"1234", chunk_size=0, packet_size=4)
        with self.assertRaises(ValueError):
            dfu.DataPump(b"1234", chunk_size=4, packet_size=0)


class FlashSafetyTests(unittest.TestCase):
    def test_normal_validate_is_allowed(self) -> None:
        self.assertIsNone(dfu.flash_safety_issue(
            skip_validate=False, signature_valid=None,
            accept_brick_risk=False))

    def test_signed_official_image_is_allowed(self) -> None:
        self.assertIsNone(dfu.flash_safety_issue(
            skip_validate=True, signature_valid=True,
            accept_brick_risk=False))

    def test_unsigned_bypass_is_blocked(self) -> None:
        issue = dfu.flash_safety_issue(
            skip_validate=True, signature_valid=None,
            accept_brick_risk=False)
        self.assertIn("--accept-brick-risk", issue or "")

    def test_invalid_signature_bypass_is_blocked(self) -> None:
        issue = dfu.flash_safety_issue(
            skip_validate=True, signature_valid=False,
            accept_brick_risk=False)
        self.assertIsNotNone(issue)

    def test_explicit_risk_override(self) -> None:
        self.assertIsNone(dfu.flash_safety_issue(
            skip_validate=True, signature_valid=False,
            accept_brick_risk=True))


class UpdaterLimitTests(unittest.TestCase):
    def _header(self, size: int, ivt: int = 0x400) -> bytes:
        header = bytearray(b"Qq")
        header += struct.pack("<I", size)
        header += struct.pack("<I", 0)
        header += b"test".ljust(16, b"\x00")
        header += struct.pack("<I", 0)
        header += struct.pack("<I", ivt)
        return bytes(header).ljust(ivt, b"\xFF") + b"\x00" * min(size, 64)

    def test_accepts_normal_image(self) -> None:
        data = self._header(1024) + b"\x00" * 1024
        self.assertEqual(dfu.check_updater_limits(data), [])

    def test_rejects_bad_magic(self) -> None:
        data = b"Pp" + b"\x00" * 0x100
        issues = dfu.check_updater_limits(data)
        self.assertTrue(any("magic" in issue for issue in issues))

    def test_rejects_oversized_span(self) -> None:
        data = self._header(dfu.MAX_IMAGE_SPAN)
        issues = dfu.check_updater_limits(data)
        self.assertTrue(any("max" in issue for issue in issues))

    def test_rejects_truncated_file(self) -> None:
        data = self._header(1024)  # header only, payload missing
        issues = dfu.check_updater_limits(data)
        self.assertTrue(any("ends before payload" in issue for issue in issues))

    def test_rejects_short_file(self) -> None:
        issues = dfu.check_updater_limits(b"Qq")
        self.assertTrue(issues)


if __name__ == "__main__":
    unittest.main()

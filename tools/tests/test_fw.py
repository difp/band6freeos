"""Tests for the Huami .fw container and HMFWSIGN trailer parser."""

from __future__ import annotations

import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.fw import (  # noqa: E402
    HMFWSIGN_MAGIC,
    HMFWSIGN_TOTAL_LEN,
    parse_fw,
    parse_hmfwsign,
)


def make_fw(payload: bytes, with_trailer: bool = True) -> bytes:
    header = bytearray()
    header += b"Qq"
    header += struct.pack("<I", len(payload))
    header += struct.pack("<I", zlib.crc32(payload) & 0xFFFFFFFF)
    header += b"1.0.0.1".ljust(16, b"\x00")
    header += struct.pack("<I", 0x60000000)
    header += struct.pack("<I", 0x400)
    header += b"\xAA\x22\x00\x00"  # security section, empty
    header += b"\xAA\x44\x00\x00"  # device admin section, empty
    if len(header) > 0x400:
        raise ValueError("header too large")
    header += b"\xFF" * (0x400 - len(header))

    data = bytes(header) + payload
    if not with_trailer:
        return data

    trailer = bytearray()
    trailer += HMFWSIGN_MAGIC
    trailer += struct.pack("<H", 0x20)
    trailer += struct.pack("<I", len(data))
    trailer += struct.pack("<I", 7)
    trailer += struct.pack("<I", 0x01000614)  # 1.0.6.20
    trailer += struct.pack("<I", 0x0100005B)  # 1.0.0.91
    trailer += struct.pack("<H", 8)
    trailer += struct.pack("<I", 0xFFFFFFFF)
    trailer += bytes(range(64))  # fake signature, not verified
    return data + bytes(trailer)


class FwTests(unittest.TestCase):
    def test_parses_container_and_trailer(self) -> None:
        report = parse_fw(make_fw(b"A" * 1024))
        self.assertIsNotNone(report.image)
        assert report.image is not None
        self.assertTrue(report.image.crc_ok)
        self.assertEqual(report.image.payload_offset, 0x400)
        self.assertEqual(report.image.size, 1024)

        trailer = report.trailer
        self.assertIsNotNone(trailer)
        assert trailer is not None
        self.assertEqual(trailer.offset, 0x400 + 1024)
        self.assertEqual(trailer.image_size, 0x400 + 1024)
        self.assertEqual(trailer.signature_type, 0x20)
        self.assertEqual(trailer.version, "1.0.6.20")
        self.assertEqual(trailer.aux_version, "1.0.0.91")
        self.assertEqual(trailer.signature_len, 64)
        self.assertFalse(report.signature_valid)
        self.assertTrue(
            any("does not verify" in note for note in report.notes))

    def test_missing_trailer_is_reported(self) -> None:
        report = parse_fw(make_fw(b"B" * 64, with_trailer=False))
        self.assertIsNone(report.trailer)
        self.assertTrue(any("no HMFWSIGN" in note for note in report.notes))

    def test_bad_payload_crc_is_reported(self) -> None:
        data = bytearray(make_fw(b"C" * 64))
        data[0x400] ^= 0xFF
        report = parse_fw(bytes(data))
        assert report.image is not None
        self.assertFalse(report.image.crc_ok)
        self.assertTrue(any("CRC32" in note for note in report.notes))

    def test_hmfwsign_header_only(self) -> None:
        data = b"\x00" * 16 + HMFWSIGN_MAGIC + bytes(40)
        self.assertIsNone(parse_hmfwsign(data, 16))

    def test_hmfwsign_wrong_magic(self) -> None:
        data = b"\x00" * 0x100
        self.assertIsNone(parse_hmfwsign(data, 0))

    def test_trailer_size_constant(self) -> None:
        self.assertEqual(len(HMFWSIGN_MAGIC), 8)
        self.assertEqual(HMFWSIGN_TOTAL_LEN, 96)


if __name__ == "__main__":
    unittest.main()

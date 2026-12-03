"""Tests for the DA1469x product/image header parser."""

from __future__ import annotations

import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.da1469x import (  # noqa: E402
    PRODUCT_HEADER_SIZE,
    analyze_flash,
    parse_image_header,
    parse_product_header,
)
from miband6lab.huami import crc16_ccitt_false  # noqa: E402


def make_product_header(active: int, update: int, config: bytes = b"") -> bytes:
    body = bytearray()
    body += b"Pp"
    body += struct.pack("<IIII", active, update, 0x00000000, 0x00000000)
    body += struct.pack(">H", 0xAA11)
    body += struct.pack("<H", len(config))
    body += config
    body += struct.pack("<H", crc16_ccitt_false(bytes(body)))
    body += b"\xFF" * (PRODUCT_HEADER_SIZE - len(body))
    return bytes(body)


def make_image(payload: bytes, version: str = "1.0.1.36", ivt_offset: int = 0x400) -> bytes:
    sections = bytearray()
    security = b"\x00\x00" + b"\x11" * 8
    sections += b"\xAA\x22" + struct.pack("<H", len(security)) + security

    header = bytearray()
    header += b"Qq"
    header += struct.pack("<I", len(payload))
    header += struct.pack("<I", zlib.crc32(payload) & 0xFFFFFFFF)
    header += version.encode("ascii").ljust(16, b"\x00")
    header += struct.pack("<I", 0x60000000)
    header += struct.pack("<I", ivt_offset)
    header += sections
    if len(header) > ivt_offset:
        raise ValueError("test header does not fit before the IVT offset")
    header += b"\xFF" * (ivt_offset - len(header))
    header += payload
    return bytes(header)


class ProductHeaderTests(unittest.TestCase):
    def test_parses_header_and_crc(self) -> None:
        raw = make_product_header(0x10000, 0x210000, b"\x01\x02\x03")
        header = parse_product_header(raw)
        self.assertIsNotNone(header)
        assert header is not None
        self.assertEqual(header.active_address, 0x10000)
        self.assertEqual(header.update_address, 0x210000)
        self.assertEqual(header.config, b"\x01\x02\x03")
        self.assertTrue(header.crc_ok)

    def test_rejects_bad_magic(self) -> None:
        self.assertIsNone(parse_product_header(b"XX" + b"\x00" * 64))

    def test_detects_crc_mismatch(self) -> None:
        raw = bytearray(make_product_header(0x10000, 0x210000))
        raw[2] ^= 0xFF  # change the active address without fixing the CRC
        header = parse_product_header(bytes(raw))
        self.assertIsNotNone(header)
        assert header is not None
        self.assertFalse(header.crc_ok)

    def test_rejects_wrong_config_type(self) -> None:
        raw = bytearray(make_product_header(0x10000, 0x210000))
        struct.pack_into(">H", raw, 18, 0xAA22)
        self.assertIsNone(parse_product_header(bytes(raw)))


class ImageHeaderTests(unittest.TestCase):
    def test_parses_image_and_sections(self) -> None:
        payload = bytes(range(256)) * 4
        raw = b"\x00" * 0x100 + make_image(payload)
        image = parse_image_header(raw, 0x100)
        self.assertIsNotNone(image)
        assert image is not None
        self.assertEqual(image.size, len(payload))
        self.assertEqual(image.version, "1.0.1.36")
        self.assertEqual(image.ivt_offset, 0x400)
        self.assertTrue(image.crc_ok)
        self.assertEqual(len(image.sections), 1)
        self.assertEqual(image.sections[0].name, "security")

    def test_bad_crc_is_reported(self) -> None:
        payload = b"\x00" * 64
        raw = bytearray(make_image(payload))
        raw[-1] ^= 0xFF
        image = parse_image_header(bytes(raw), 0)
        assert image is not None
        self.assertFalse(image.crc_ok)

    def test_short_buffer_is_safe(self) -> None:
        self.assertIsNone(parse_image_header(b"Qq\x01", 0))


class FlashAnalysisTests(unittest.TestCase):
    def test_finds_product_header_and_both_images(self) -> None:
        slot0 = 0x10000
        slot1 = 0x210000
        payload0 = b"A" * 1024
        payload1 = b"B" * 2048

        flash = bytearray(b"\xFF" * (slot1 + 0x400 + len(payload1)))
        flash[0:PRODUCT_HEADER_SIZE] = make_product_header(slot0, slot1)
        flash[slot0 : slot0 + 0x400 + len(payload0)] = make_image(payload0)
        flash[slot1 : slot1 + 0x400 + len(payload1)] = make_image(payload1)

        analysis = analyze_flash(bytes(flash))
        self.assertEqual(len(analysis.product_headers), 1)
        self.assertEqual(len(analysis.images), 2)
        self.assertEqual({image.size for image in analysis.images}, {1024, 2048})
        self.assertTrue(all(image.crc_ok for image in analysis.images))

    def test_erased_flash_is_recognized(self) -> None:
        analysis = analyze_flash(b"\xFF" * 0x20000)
        self.assertEqual(len(analysis.erased_blocks), 2)
        self.assertEqual(analysis.product_headers, [])

    def test_huami_marker_scan(self) -> None:
        flash = bytearray(b"\x00" * 0x2000)
        flash[0x100:0x110] = b"Mi Smart Band 6"
        flash[0x800:0x804] = b"UIHH"
        analysis = analyze_flash(bytes(flash))
        self.assertEqual(analysis.marker_hits["Mi Smart Band 6"], [0x100])
        self.assertEqual(analysis.marker_hits["UIHH"], [0x800])


if __name__ == "__main__":
    unittest.main()

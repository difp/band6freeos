"""Tests for Huami image detection. No device or vendor files required."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.huami import (  # noqa: E402
    MB6_FW_HEADER,
    MB6_FW_HEADER_OFFSET,
    ImageType,
    crc16_ccitt_false,
    describe,
    find_version,
)


def make_firmware() -> bytes:
    """A synthetic file with the Mi Band 6 header, version and product string."""
    data = bytearray(0x400)
    data[MB6_FW_HEADER_OFFSET : MB6_FW_HEADER_OFFSET + len(MB6_FW_HEADER)] = MB6_FW_HEADER
    marker = b"V%d.%d.%d.%d\x00\x00\x00\x00"
    pos = 0x100
    data[pos : pos + len(marker)] = marker
    data[pos + len(marker) : pos + len(marker) + 8] = b"1.0.1.36"
    product = b"Mi Smart Band 6\x00"
    data[0x200 : 0x200 + len(product)] = product
    return bytes(data)


class CrcTests(unittest.TestCase):
    def test_ccitt_false_known_vector(self) -> None:
        self.assertEqual(crc16_ccitt_false(b"123456789"), 0x29B1)

    def test_ccitt_false_empty(self) -> None:
        self.assertEqual(crc16_ccitt_false(b""), 0xFFFF)


class FirmwareTests(unittest.TestCase):
    def test_detects_firmware(self) -> None:
        image = describe(make_firmware())
        self.assertEqual(image.type, ImageType.FIRMWARE)
        self.assertEqual(image.header_offset, MB6_FW_HEADER_OFFSET)
        self.assertEqual(image.version, "1.0.1.36")
        self.assertEqual(image.product, "Mi Smart Band 6")

    def test_version_marker_must_be_aligned(self) -> None:
        data = bytearray(0x100)
        marker = b"V%d.%d.%d.%d\x00\x00\x00\x00"
        # Place the marker at an odd offset; the parser must ignore it.
        data[3 : 3 + len(marker)] = marker
        data[3 + len(marker) : 3 + len(marker) + 8] = b"9.9.9.99"
        self.assertIsNone(find_version(bytes(data)))

    def test_version_is_exactly_eight_bytes(self) -> None:
        data = bytearray(0x200)
        marker = b"V%d.%d.%d.%d\x00\x00\x00\x00"
        pos = 0x40
        data[pos : pos + len(marker)] = marker
        start = pos + len(marker)
        data[start : start + 8] = b"1.0.1.36"
        data[start + 8 : start + 16] = b"JUNKJUNK"
        self.assertEqual(find_version(bytes(data)), "1.0.1.36")

    def test_reads_new_style_firmware_version(self) -> None:
        # 1.0.6.20 layout: a "Qq" container header, a container version
        # ("1.0.0.1") at 0x0A, and the real version as a C string at 0x610.
        data = bytearray(0x1000)
        data[0:2] = b"Qq"
        data[0x0A : 0x0A + 8] = b"1.0.0.1\x00"
        data[MB6_FW_HEADER_OFFSET : MB6_FW_HEADER_OFFSET + len(MB6_FW_HEADER)] = MB6_FW_HEADER
        data[0x610:0x619] = b"1.0.6.20\x00"
        image = describe(bytes(data))
        self.assertEqual(image.type, ImageType.FIRMWARE)
        self.assertEqual(image.version, "1.0.6.20")

    def test_random_bytes_are_unknown(self) -> None:
        image = describe(b"\x00\x01\x02\x03" * 64)
        self.assertEqual(image.type, ImageType.UNKNOWN)
        self.assertIsNone(image.version)


class ResourceTests(unittest.TestCase):
    def test_hmres_at_zero(self) -> None:
        image = describe(b"HMRES" + b"\x00" * 64)
        self.assertEqual(image.type, ImageType.RESOURCES)
        self.assertEqual(image.header_offset, 0)

    def test_neres_at_new_offset(self) -> None:
        image = describe(b"\x00" * 0x0D + b"NERES" + b"\x00" * 64)
        self.assertEqual(image.type, ImageType.RESOURCES)
        self.assertEqual(image.header_offset, 0x0D)

    def test_neres_resource_version(self) -> None:
        image = describe(b"\x00" * 0x09 + b"NERES" + bytes([59]) + b"\xFF" * 64)
        self.assertEqual(image.type, ImageType.RESOURCES)
        self.assertEqual(image.header_offset, 0x09)
        self.assertEqual(image.resource_version, 59)

    def test_short_file(self) -> None:
        image = describe(b"HM")
        self.assertEqual(image.type, ImageType.UNKNOWN)


class WatchfaceTests(unittest.TestCase):
    def _watchface(self, version: int = 1) -> bytes:
        data = bytearray(0x100)
        data[0:4] = b"UIHH"
        data[4] = version
        struct.pack_into("<I", data, 87 - 8, 1234)  # parameter buffer size
        struct.pack_into("<I", data, 87 - 4, 56)  # parameters info size
        return bytes(data)

    def test_detects_watchface(self) -> None:
        image = describe(self._watchface())
        self.assertEqual(image.type, ImageType.WATCHFACE)
        self.assertIsNotNone(image.watchface)
        assert image.watchface is not None
        self.assertEqual(image.watchface.version, 1)
        self.assertEqual(image.watchface.header_len, 87)
        self.assertEqual(image.watchface.parameter_buffer_size, 1234)
        self.assertEqual(image.watchface.parameters_info_size, 56)

    def test_rejects_unknown_ui_version(self) -> None:
        image = describe(self._watchface(version=9))
        self.assertEqual(image.type, ImageType.UNKNOWN)

    def test_short_watchface_is_flagged(self) -> None:
        image = describe(b"UIHH\x01" + b"\x00" * 10)
        self.assertEqual(image.type, ImageType.WATCHFACE)
        assert image.watchface is not None
        self.assertTrue(any("shorter" in note for note in image.watchface.notes))


if __name__ == "__main__":
    unittest.main()

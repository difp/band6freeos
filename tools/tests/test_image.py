"""Tests for the Qq image builder and version patcher."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab import image  # noqa: E402
from miband6lab.da1469x import parse_image_header  # noqa: E402
from miband6lab.fw import HMFWSIGN_MAGIC, HMFWSIGN_TOTAL_LEN  # noqa: E402
from miband6lab.huami import crc32  # noqa: E402


def make_payload(version: bytes = b"1.0.6.20") -> bytes:
    # The version must be at or after file offset 0x400; the payload starts
    # there, so offset 0x40 inside the payload is file offset 0x440.
    return b"\x00" * 0x40 + version + b"\x00" + b"\xAA" * 0x200


def add_trailer(data: bytes, version: str = "1.0.6.20") -> bytes:
    parts = [int(p) for p in version.split(".")]
    packed = (parts[0] << 24) | (parts[1] << 16) | (parts[2] << 8) | parts[3]
    trailer = bytearray()
    trailer += HMFWSIGN_MAGIC
    trailer += struct.pack("<H", 0x20)
    trailer += struct.pack("<I", len(data))
    trailer += struct.pack("<I", 7)
    trailer += struct.pack("<I", packed)
    trailer += struct.pack("<I", 0x0100005B)
    trailer += struct.pack("<H", 8)
    trailer += struct.pack("<I", 0xFFFFFFFF)
    trailer += bytes(range(64))
    assert len(trailer) == HMFWSIGN_TOTAL_LEN
    return data + bytes(trailer)


class BuildImageTests(unittest.TestCase):
    def test_header_and_payload(self) -> None:
        payload = make_payload()
        built = image.build_image(payload, version="1.0.0.1", timestamp=0x5C7DE39C)
        self.assertEqual(len(built.data), 0x400 + len(payload))
        self.assertTrue(built.data.startswith(b"Qq"))
        self.assertEqual(struct.unpack_from("<I", built.data, 2)[0], len(payload))
        self.assertEqual(struct.unpack_from("<I", built.data, 6)[0], crc32(payload))
        self.assertEqual(struct.unpack_from("<I", built.data, 0x1A)[0], 0x5C7DE39C)
        self.assertEqual(struct.unpack_from("<I", built.data, 0x1E)[0], 0x400)
        self.assertEqual(built.data[0x400:], payload)

    def test_parse_round_trip(self) -> None:
        payload = make_payload()
        data = image.build_image(payload).data
        parsed = parse_image_header(data, 0)
        assert parsed is not None
        self.assertTrue(parsed.crc_ok)
        self.assertEqual(parsed.size, len(payload))
        self.assertEqual(parsed.payload_offset, 0x400)
        self.assertEqual(parsed.ivt_offset, 0x400)
        self.assertEqual(image.payload_bytes(data), payload)

    def test_validate_empty(self) -> None:
        data = image.build_image(make_payload()).data
        self.assertEqual(image.validate(data), [])

    def test_validate_bad_crc(self) -> None:
        data = bytearray(image.build_image(make_payload()).data)
        data[0x400] ^= 0xFF
        self.assertTrue(any("CRC32" in issue for issue in image.validate(bytes(data))))

    def test_rejects_short_payload(self) -> None:
        with self.assertRaises(ValueError):
            image.build_image(b"1234")

    def test_free_form_version_field(self) -> None:
        built = image.build_image(make_payload(), version="zephyr-diag")
        self.assertEqual(built.data[0x0A:0x1A], b"zephyr-diag".ljust(16, b"\x00"))
        parsed = parse_image_header(built.data, 0)
        assert parsed is not None
        self.assertEqual(parsed.version, "zephyr-diag")

    def test_version_field_too_long(self) -> None:
        with self.assertRaises(ValueError):
            image.build_image(make_payload(), version="x" * 17)


class PatchVersionTests(unittest.TestCase):
    def test_patch_repairs_crc_and_trailer(self) -> None:
        data = add_trailer(image.build_image(make_payload()).data)
        patched = image.patch_version(data, "1.0.6.21")

        self.assertEqual(len(patched), len(data))
        self.assertIn(b"1.0.6.21\x00", patched)
        self.assertNotIn(b"1.0.6.20\x00", patched)

        parsed = parse_image_header(patched, 0)
        assert parsed is not None
        self.assertTrue(parsed.crc_ok)
        self.assertEqual(parsed.size, len(make_payload()))

        trailer_offset = 0x400 + len(make_payload())
        self.assertEqual(patched[trailer_offset:trailer_offset + 8], HMFWSIGN_MAGIC)
        self.assertEqual(struct.unpack_from("<I", patched, trailer_offset + 0x12)[0],
                         0x01000615)

    def test_patch_requires_same_length(self) -> None:
        data = image.build_image(make_payload()).data
        with self.assertRaises(ValueError):
            image.patch_version(data, "1.0.6.100")

    def test_patch_rejects_invalid_version(self) -> None:
        data = image.build_image(make_payload()).data
        with self.assertRaises(ValueError):
            image.patch_version(data, "1.0.6")
        with self.assertRaises(ValueError):
            image.patch_version(data, "1.0.6.256")

    def test_patch_without_trailer(self) -> None:
        data = image.build_image(make_payload()).data
        patched = image.patch_version(data, "1.0.6.21")
        parsed = parse_image_header(patched, 0)
        assert parsed is not None
        self.assertTrue(parsed.crc_ok)


class StripTrailerTests(unittest.TestCase):
    def test_strip(self) -> None:
        base = image.build_image(make_payload()).data
        with_trailer = add_trailer(base)
        self.assertEqual(image.strip_hmfwsign(with_trailer), base)

    def test_strip_no_trailer(self) -> None:
        base = image.build_image(make_payload()).data
        self.assertEqual(image.strip_hmfwsign(base), base)


if __name__ == "__main__":
    unittest.main()

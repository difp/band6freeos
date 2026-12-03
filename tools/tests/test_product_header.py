"""Tests for the DA1469x product-header builder."""

from __future__ import annotations

import hashlib
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.da1469x import (  # noqa: E402
    FLASH_PROFILES,
    PRODUCT_HEADER_SIZE,
    build_product_header,
    parse_product_header,
    update_product_header,
)


class ProductHeaderTests(unittest.TestCase):
    def test_matches_ezflashcli_vector(self) -> None:
        # SHA-256 of ezFlashCLI 1.0.29 make_product_header() for the
        # Mi Band 6 flash, active = update = 0x10000.
        header = build_product_header(0x10000, 0x10000, flash="W25Q256JW")
        self.assertEqual(len(header), PRODUCT_HEADER_SIZE)
        self.assertEqual(
            hashlib.sha256(header).hexdigest(),
            "6cd7856c01f1659abfa597b300f7be290565e5647633160a5bf7f1c15509cb74",
        )

    def test_layout(self) -> None:
        header = build_product_header(0x10000, 0x20000, flash="W25Q256JW")
        self.assertEqual(header[:2], b"Pp")
        self.assertEqual(struct.unpack_from("<I", header, 2)[0], 0x10000)
        self.assertEqual(struct.unpack_from("<I", header, 6)[0], 0x20000)
        self.assertEqual(struct.unpack_from("<I", header, 10)[0], 0xA8A500EB)
        self.assertEqual(struct.unpack_from("<I", header, 14)[0], 0x66)
        self.assertEqual(struct.unpack_from(">H", header, 18)[0], 0xAA11)
        self.assertEqual(struct.unpack_from("<H", header, 20)[0], 3)
        self.assertEqual(header[22:25], bytes([0x31, 0x02, 0x07]))
        self.assertEqual(header[27:], b"\xFF" * (PRODUCT_HEADER_SIZE - 27))
        self.assertEqual(
            struct.unpack_from("<H", header, 25)[0],
            parse_product_header(header, 0).crc_stored,
        )

    def test_parse_round_trip(self) -> None:
        header = build_product_header(0x10000, 0x30000, flash="W25Q128JW")
        parsed = parse_product_header(header, 0)
        assert parsed is not None
        self.assertTrue(parsed.crc_ok)
        self.assertEqual(parsed.active_address, 0x10000)
        self.assertEqual(parsed.update_address, 0x30000)
        self.assertEqual(parsed.burstcmda, FLASH_PROFILES["W25Q128JW"].burstcmda)
        self.assertEqual(parsed.config, bytes([0x31, 0x02, 0x07]))

    def test_empty_config(self) -> None:
        header = build_product_header(
            0x10000, flash="W25Q256JW", write_config=b"")
        parsed = parse_product_header(header, 0)
        assert parsed is not None
        self.assertTrue(parsed.crc_ok)
        self.assertEqual(parsed.config, b"")

    def test_custom_burst_values(self) -> None:
        header = build_product_header(
            0x10000, burstcmda=0x11223344, burstcmdb=0x55667788,
            write_config=b"\xAB\xCD")
        parsed = parse_product_header(header, 0)
        assert parsed is not None
        self.assertEqual(parsed.burstcmda, 0x11223344)
        self.assertEqual(parsed.burstcmdb, 0x55667788)
        self.assertEqual(parsed.config, b"\xAB\xCD")

    def test_missing_flash_parameters(self) -> None:
        with self.assertRaises(ValueError):
            build_product_header(0x10000)

    def test_rejects_bad_address(self) -> None:
        with self.assertRaises(ValueError):
            build_product_header(-1, flash="W25Q256JW")
        with self.assertRaises(ValueError):
            build_product_header(1 << 32, flash="W25Q256JW")

    def test_rejects_small_header(self) -> None:
        with self.assertRaises(ValueError):
            build_product_header(0x10000, flash="W25Q256JW", header_size=0x800)

    def test_bad_crc_is_detected(self) -> None:
        header = bytearray(build_product_header(0x10000, flash="W25Q256JW"))
        header[10] ^= 0xFF
        parsed = parse_product_header(bytes(header), 0)
        assert parsed is not None
        self.assertFalse(parsed.crc_ok)


class UpdateProductHeaderTests(unittest.TestCase):
    def test_patches_update_address_and_crc(self) -> None:
        original = build_product_header(0x10000, 0x10000, flash="W25Q256JW")
        patched = update_product_header(original, 0x300000)
        parsed = parse_product_header(patched, 0)
        assert parsed is not None
        self.assertTrue(parsed.crc_ok)
        self.assertEqual(parsed.active_address, 0x10000)
        self.assertEqual(parsed.update_address, 0x300000)
        self.assertEqual(parsed.config, bytes([0x31, 0x02, 0x07]))
        self.assertEqual(len(patched), len(original))

    def test_override_active_address(self) -> None:
        original = build_product_header(0x10000, flash="W25Q256JW")
        patched = update_product_header(original, 0x20000,
                                        active_address=0x40000)
        parsed = parse_product_header(patched, 0)
        assert parsed is not None
        self.assertEqual(parsed.active_address, 0x40000)
        self.assertEqual(parsed.update_address, 0x20000)

    def test_rejects_bad_input(self) -> None:
        with self.assertRaises(ValueError):
            update_product_header(b"Pp" + bytes(20), 0x2000)
        header = bytearray(build_product_header(0x10000, flash="W25Q256JW"))
        header[10] ^= 0xFF
        with self.assertRaises(ValueError):
            update_product_header(bytes(header), 0x2000)


if __name__ == "__main__":
    unittest.main()

"""Tests for the recovered Mi Band 6 NVMS partition table."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab import nvms  # noqa: E402


class TableTests(unittest.TestCase):
    def test_table_is_14_six_byte_entries(self) -> None:
        self.assertEqual(len(nvms.MB6_NVMS_TABLE), 14 * 6)
        self.assertEqual(len(nvms.MB6_PARTITIONS), 14)

    def test_ids_are_unique(self) -> None:
        ids = [part.id for part in nvms.MB6_PARTITIONS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_product_header_is_first_two_sectors(self) -> None:
        header = next(p for p in nvms.MB6_PARTITIONS if p.id == 0x13)
        self.assertEqual(header.start, 0)
        self.assertEqual(header.size, 0x2000)
        self.assertEqual(header.end, 0x2000)

    def test_firmware_slots(self) -> None:
        slot_a, slot_b = nvms.firmware_slots()
        self.assertEqual((slot_a.id, slot_a.start, slot_a.size),
                         (0x11, 0x2000, 0x2FE000))
        self.assertEqual((slot_b.id, slot_b.start, slot_b.size),
                         (0x12, 0x400000, 0x2FE000))
        self.assertEqual(slot_a.end, 0x300000)
        self.assertEqual(slot_b.end, 0x6FE000)

    def test_map_is_contiguous_and_covers_32_mib(self) -> None:
        parts = nvms.MB6_PARTITIONS
        for previous, current in zip(parts, parts[1:]):
            self.assertEqual(previous.end, current.start,
                             (hex(previous.id), hex(current.id)))
        self.assertEqual(parts[0].start, 0)
        self.assertEqual(parts[-1].end, 32 * 1024 * 1024)

    def test_zero_size_is_inferred_from_next_start(self) -> None:
        raw = struct.pack("<HHBBHHBB", 0x10, 0, 0x21, 0, 0x20, 0x10, 0x22, 0)
        parts = nvms.parse_nvms_table(raw, count=2)
        self.assertEqual(parts[0].size_sectors, 0x10)
        self.assertEqual(parts[0].size, 0x10000)

    def test_last_entry_cannot_infer_size(self) -> None:
        raw = struct.pack("<HHBB", 0x10, 0, 0x21, 0)
        with self.assertRaises(ValueError):
            nvms.parse_nvms_table(raw, count=1)

    def test_short_table_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            nvms.parse_nvms_table(b"\x00" * 6, count=2)

    def test_known_ids_have_names(self) -> None:
        names = {part.id: part.name for part in nvms.MB6_PARTITIONS}
        self.assertIn("product header", names[0x13])
        self.assertEqual(names[0x11], "firmware slot A")
        self.assertEqual(names[0x12], "firmware slot B")


class FormatTests(unittest.TestCase):
    def test_table_lists_both_slots_and_total(self) -> None:
        text = nvms.format_table()
        self.assertIn("0x11", text)
        self.assertIn("0x12", text)
        self.assertIn("0x00002000", text)
        self.assertIn("0x00400000", text)
        self.assertIn("32 MiB", text)


if __name__ == "__main__":
    unittest.main()

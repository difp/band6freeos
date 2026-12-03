"""Tests for the HCI-over-CMI mapping."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.hci import (  # noqa: E402
    CMI_FRAME_HDR,
    OBSERVED_CMDS,
    PKT_ACL,
    PKT_CMD,
    PKT_EVT,
    classify_a0,
    hci_name,
    hci_param_len,
    ogf_ocf,
    pack_cmd,
    selftest,
    unpack_cmd,
    validate_observed,
)


class OpcodeTests(unittest.TestCase):
    def test_ogf_ocf(self) -> None:
        self.assertEqual(ogf_ocf(0x0C03), (0x03, 0x003))
        self.assertEqual(ogf_ocf(0x2005), (0x08, 0x005))
        self.assertEqual(ogf_ocf(0xFC17), (0x3F, 0x017))

    def test_standard_lengths(self) -> None:
        expected = {
            0x0C03: 0,      # Reset
            0x2005: 6,      # LE Set Random Address
            0x2008: 32,     # LE Set Advertising Data
            0x200A: 1,      # LE Set Advertising Enable
            0x2017: 32,     # LE Encrypt
            0x2018: 0,      # LE Rand
            0x201A: 18,     # LE Long Term Key Request Reply
            0x201B: 2,      # LE Long Term Key Request Negative Reply
            0x2025: 0,      # LE Read Local P-256 Public Key
            0x2026: 64,     # LE Generate DHKey
            0x2027: 39,     # LE Add Device To Resolving List
            0x2031: 3,      # LE Set Default PHY
        }
        for opcode, length in expected.items():
            self.assertEqual(hci_param_len(opcode), length, hex(opcode))

    def test_names(self) -> None:
        self.assertEqual(hci_name(0x201A), "LE Long Term Key Request Reply")
        self.assertEqual(hci_name(0x1405), "Read BD_ADDR")
        self.assertTrue(hci_name(0xFFFF).startswith("HCI 0x"))


class FrameTests(unittest.TestCase):
    def test_command_layout(self) -> None:
        params = bytes(range(6))
        frame = pack_cmd(0x2005, params, handle=0)
        self.assertEqual(frame[:3], b"\x05\x05\x08")
        self.assertEqual(frame[3:5], b"\x00\x00")       # a1 = handle
        self.assertEqual(frame[5:7], b"\x05\x20")       # a2 = opcode
        self.assertEqual(frame[7:9], b"\x06\x00")       # len
        self.assertEqual(frame[9:], params)
        self.assertEqual(len(frame), CMI_FRAME_HDR + 6)

    def test_command_layout_with_handle(self) -> None:
        frame = pack_cmd(0x201A, b"\x01\x00" + b"\x11" * 16, handle=0x0042)
        self.assertEqual(frame[3:5], b"\x42\x00")
        self.assertEqual(frame[5:7], b"\x1a\x20")
        handle, opcode, params = unpack_cmd(frame)
        self.assertEqual((handle, opcode), (0x0042, 0x201A))
        self.assertEqual(len(params), 18)

    def test_unpack_rejects_wrong_class(self) -> None:
        frame = bytearray(pack_cmd(0x0C03))
        frame[1:3] = PKT_EVT.to_bytes(2, "little")
        with self.assertRaises(ValueError):
            unpack_cmd(bytes(frame))

    def test_unpack_rejects_length_mismatch(self) -> None:
        frame = pack_cmd(0x0C03)
        with self.assertRaises(ValueError):
            unpack_cmd(frame[:-1])


class ClassificationTests(unittest.TestCase):
    def test_transport_classes(self) -> None:
        self.assertEqual(classify_a0(PKT_ACL), "acl-data")
        self.assertEqual(classify_a0(PKT_CMD), "hci-command")
        self.assertEqual(classify_a0(PKT_EVT), "hci-event")
        self.assertEqual(classify_a0(0x0803), "iso-data")
        self.assertEqual(classify_a0(0x0807), "vendor")

    def test_app_groups(self) -> None:
        self.assertEqual(classify_a0(0x0C14), "connection-control")
        self.assertEqual(classify_a0(0x0D17), "gatt-client")
        self.assertEqual(classify_a0(0x0E01), "gatt-server")
        self.assertEqual(classify_a0(0x0A00), "gatt-database")
        self.assertEqual(classify_a0(0x0B01), "gap-le-advertising")

    def test_unknown(self) -> None:
        self.assertEqual(classify_a0(0x1234), "unknown")


class ObservedTests(unittest.TestCase):
    def test_registry_is_non_empty(self) -> None:
        self.assertGreaterEqual(len(OBSERVED_CMDS), 20)

    def test_observed_lengths_match_spec(self) -> None:
        rows = validate_observed()
        allowed = {"match", "padded", "vendor", "unknown-length",
                   "unresolved", "xiaomi-layout"}
        bad = [row for row in rows if row["verdict"] not in allowed]
        self.assertEqual(bad, [])

    def test_majority_are_exact(self) -> None:
        rows = validate_observed()
        exact = [row for row in rows if row["verdict"] == "match"]
        self.assertGreaterEqual(len(exact), 15)

    def test_embedded_selftest(self) -> None:
        self.assertTrue(selftest())


if __name__ == "__main__":
    unittest.main()

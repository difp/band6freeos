import struct
import unittest

from miband6lab import modules


def _bl(addr: int, target: int) -> bytes:
    """Encode a Thumb ``BL`` from *addr* to *target*."""
    imm = target - (addr + 4)
    sign = (imm >> 24) & 1
    i1 = (imm >> 23) & 1
    i2 = (imm >> 22) & 1
    imm10 = (imm >> 12) & 0x3FF
    imm11 = (imm >> 1) & 0x7FF
    j1 = (1 - i1) ^ sign
    j2 = (1 - i2) ^ sign
    first = 0xF000 | (sign << 10) | imm10
    second = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", first, second)


ECDSa = 0x3000
WRITER = 0x3100
TYPES = (0x00, 0x01, 0x02, 0x82, 0x08)


def _synthetic() -> bytearray:
    data = bytearray(0x4000)
    for index, type_ in enumerate(TYPES):
        table = 0x300 + index * 0x40
        base = 0x1000 + index * 0x400
        struct.pack_into("<II", data, 0x100 + index * 8, type_, table)
        ops = [
            base,
            base + 0x20,
            base + 0x40,
            base + 0x60,
            base + 0x80,
            0,
            0,
        ]
        for op_index, value in enumerate(ops):
            struct.pack_into("<I", data, table + op_index * 4, value)
    # firmware validate -> ECDSA verifier
    data[0x1064:0x1068] = _bl(0x1064, ECDSa)
    # firmware finish -> product-header writer
    data[0x1084:0x1088] = _bl(0x1084, WRITER)
    return data


def _audit(data: bytes):
    return modules.audit_payload(
        bytes(data), registry=0x100, ecdsa_verifier=ECDSa,
        product_header_writer=WRITER,
    )


class BlEncodingTest(unittest.TestCase):
    def test_forward(self):
        data = bytearray(0x2000)
        data[0x100:0x104] = _bl(0x100, 0x1800)
        self.assertEqual(modules.bl_callers(bytes(data), 0x1800), [0x100])

    def test_backward(self):
        data = bytearray(0x2000)
        data[0x800:0x804] = _bl(0x800, 0x200)
        self.assertEqual(modules.bl_callers(bytes(data), 0x200), [0x800])


class AuditTest(unittest.TestCase):
    def test_expected_layout_passes(self):
        report = _audit(_synthetic())
        self.assertTrue(report.ok, [c.detail for c in report.failures])
        self.assertEqual(report.module(0x00).name, "firmware")
        self.assertEqual(report.module(0x00).limit, 0x2FE000)

    def test_extract_payload_accepts_raw(self):
        payload, offset = modules.extract_payload(b"not an image")
        self.assertEqual((payload, offset), (b"not an image", 0))

    def test_missing_type_fails(self):
        data = _synthetic()
        struct.pack_into("<I", data, 0x100 + 4 * 8, 0)
        report = _audit(data)
        check = next(c for c in report.checks if c.name == "registry")
        self.assertFalse(check.ok)
        self.assertIn("0x08", check.detail)

    def test_ecdsa_called_from_wrong_module_fails(self):
        data = _synthetic()
        # move the ECDSA call from firmware validate to font validate
        data[0x1064:0x1068] = _bl(0x1064, 0x1064)  # harmless branch target
        data[0x1464:0x1468] = _bl(0x1464, ECDSa)
        report = _audit(data)
        check = next(c for c in report.checks if c.name == "ecdsa-verifier")
        self.assertFalse(check.ok)

    def test_two_verifier_callers_fails(self):
        data = _synthetic()
        data[0x1068:0x106C] = _bl(0x1068, ECDSa)
        report = _audit(data)
        check = next(c for c in report.checks if c.name == "ecdsa-verifier")
        self.assertFalse(check.ok)

    def test_writer_outside_finish_fails(self):
        data = _synthetic()
        data[0x1084:0x1088] = _bl(0x1084, 0x1084)
        data[0x1664:0x1668] = _bl(0x1664, WRITER)
        report = _audit(data)
        check = next(c for c in report.checks if c.name == "product-header-writer")
        self.assertFalse(check.ok)

    def test_direct_finish_caller_fails(self):
        data = _synthetic()
        data[0x2000:0x2004] = _bl(0x2000, 0x1080)
        report = _audit(data)
        check = next(c for c in report.checks if c.name == "finish-entry")
        self.assertFalse(check.ok)

    def test_report_format(self):
        text = modules.format_report(_audit(_synthetic()))
        self.assertIn("unsigned file types cannot commit", text)
        self.assertIn("0x00 firmware", text)


if __name__ == "__main__":
    unittest.main()

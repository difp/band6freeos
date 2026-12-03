"""Tests for the pure-Python secp256k1 ECDSA verifier."""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab import secp256k1  # noqa: E402

try:  # only used as an independent oracle; the tool itself needs no deps
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import (
        decode_dss_signature,
    )
    HAVE_CRYPTOGRAPHY = True
except Exception:  # pragma: no cover
    HAVE_CRYPTOGRAPHY = False


class CurveTests(unittest.TestCase):
    def test_public_key_is_on_curve(self) -> None:
        x, y = secp256k1.HUAMI_PUBLIC_KEY
        self.assertEqual((y * y - x * x * x - 7) % secp256k1.P, 0)

    def test_generator_order(self) -> None:
        self.assertIsNone(secp256k1._mul((secp256k1.GX, secp256k1.GY),
                                        secp256k1.N))

    def test_generator_is_on_curve(self) -> None:
        y2 = (secp256k1.GY * secp256k1.GY) % secp256k1.P
        x3 = (secp256k1.GX ** 3 + 7) % secp256k1.P
        self.assertEqual(y2, x3)


class VerifyTests(unittest.TestCase):
    def test_rejects_short_signature(self) -> None:
        self.assertFalse(secp256k1.verify(b"data", b"\x00" * 63))

    def test_rejects_zero_scalars(self) -> None:
        self.assertFalse(secp256k1.verify(b"data", b"\x00" * 64))

    @unittest.skipUnless(HAVE_CRYPTOGRAPHY, "cryptography not installed")
    def test_matches_cryptography_signatures(self) -> None:
        import os

        key = ec.derive_private_key(
            int.from_bytes(os.urandom(32), "big") %
            (secp256k1.N - 1) + 1,
            ec.SECP256K1(),
        )
        numbers = key.public_key().public_numbers()
        public_key = (numbers.x, numbers.y)

        for message in (b"", b"Huami", b"\x00" * 4096):
            der = key.sign(message, ec.ECDSA(hashes.SHA256()))
            r, s = decode_dss_signature(der)
            raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
            self.assertTrue(
                secp256k1.verify(message, raw, public_key),
                f"failed to verify {message[:8]!r}",
            )
            tampered = bytes([raw[0] ^ 0x01]) + raw[1:]
            self.assertFalse(secp256k1.verify(message, tampered, public_key))

    @unittest.skipUnless(HAVE_CRYPTOGRAPHY, "cryptography not installed")
    def test_digest_entry_point(self) -> None:
        key = ec.derive_private_key(1, ec.SECP256K1())
        message = b"digest check"
        der = key.sign(message, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        public_key = (secp256k1.GX, secp256k1.GY)
        digest = hashlib.sha256(message).digest()
        self.assertTrue(secp256k1.verify_digest(digest, raw, public_key))
        self.assertFalse(
            secp256k1.verify_digest(b"\x00" * 32, raw, public_key))


if __name__ == "__main__":
    unittest.main()

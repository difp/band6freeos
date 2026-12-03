"""Minimal secp256k1 ECDSA verification.

Huami signs Mi Band 6 ``.fw`` files with ECDSA over secp256k1 and SHA-256.
The signature is 64 raw bytes, ``r || s`` (no DER wrapper), and the signed
message is the whole file up to and including the 32-byte ``HMFWSIGN``
trailer header.

Only verification is implemented: the private key is Huami's and is not
needed to check or to understand the format.  Pure Python keeps the host
tools dependency-free.
"""

from __future__ import annotations

import hashlib


P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8

# Huami firmware-signing key, recovered from the Mi Band 6 updater
# (payload offset 0x18fa87 in firmware 1.0.6.20).
HUAMI_PUBLIC_KEY = (
    0x4C5EE3BE1FC08452F8B7064CBEC0BD13B65A9FCED76ACF9D87C7FBA91ADD3DD5,
    0x85356D12DBB8278E4B3C8B61C40B87C62AB613C1F0F69F8C21B90BDE5856687E,
)


def _inv(value: int, modulus: int = P) -> int:
    return pow(value, modulus - 2, modulus)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    x1, y1 = a
    x2, y2 = b
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if a == b:
        slope = (3 * x1 * x1) * _inv(2 * y1) % P
    else:
        slope = (y2 - y1) * _inv(x2 - x1) % P
    x3 = (slope * slope - x1 - x2) % P
    return x3, (slope * (x1 - x3) - y1) % P


def _mul(point, scalar: int):
    result = None
    addend = point
    while scalar:
        if scalar & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        scalar >>= 1
    return result


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def verify_digest(digest: bytes, signature: bytes,
                  public_key=HUAMI_PUBLIC_KEY) -> bool:
    """Verify a raw ``r || s`` signature over a 32-byte digest."""

    if len(signature) != 64:
        return False
    if len(digest) != 32:
        return False
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    if not (1 <= r < N and 1 <= s < N):
        return False

    z = int.from_bytes(digest, "big")
    w = _inv(s, N)
    u1 = z * w % N
    u2 = r * w % N
    point = _add(_mul((GX, GY), u1), _mul(public_key, u2))
    if point is None:
        return False
    return point[0] % N == r


def verify(data: bytes, signature: bytes,
           public_key=HUAMI_PUBLIC_KEY) -> bool:
    """Verify a raw ``r || s`` signature over ``data`` (SHA-256)."""

    return verify_digest(sha256(data), signature, public_key)

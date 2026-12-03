"""
EC authentication handshake for Mi Band 6.

The handshake is a three-message exchange over the chunked-transfer
characteristic (UUID 00000016-...). It uses ECDH on sect163r2 to derive
a session key, then proves knowledge of the pairing key by encrypting a
device-supplied nonce with both the pairing key and the session key.

Protocol
--------
    host -> band   [03]                                  (init)
    host -> band   [00]                                  (init)
    host -> band   [04 02 00 02] + client_pub (48 B)      (public key)
    band -> host   [10 04 01] + nonce (16 B) + band_pub (48 B)
    host -> band   [05] + AES-ECB(pairing_key, nonce)
                        + AES-ECB(session_key, nonce)
    band -> host   [10 05 01]                             (success)

where
    shared       = ECDH_sect163r2(client_priv, band_pub)     (24 bytes)
    session_key  = shared[8:24] XOR pairing_key              (16 bytes)
"""
import os

from . import k163
from . import chunked
from .chunked import write_message


def _aes_ecb_encrypt(key: bytes, block: bytes) -> bytes:
    """AES-128 ECB encryption of one 16-byte block.

    ``cryptography`` is preferred; pycryptodome is accepted as a fallback.
    Both are only needed for a live authentication, not for file analysis.
    """
    if len(key) != 16 or len(block) != 16:
        raise ValueError("AES-128 needs a 16-byte key and a 16-byte block")
    try:
        from cryptography.hazmat.primitives.ciphers import (
            Cipher,
            algorithms,
            modes,
        )
    except ImportError:
        from Crypto.Cipher import AES  # type: ignore[import-not-found]

        return AES.new(key, AES.MODE_ECB).encrypt(block)
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return encryptor.update(block) + encryptor.finalize()


class AuthError(Exception):
    pass


# Preserve the historical scalar sampling range used by the handshake.
_LEGACY_SCALAR_LIMIT = 0x040000000000000000292FE77E70C12A4234C33


def _new_keypair():
    """Generate a sect163r2 key pair valid for the handshake."""
    while True:
        words = k163._bytes_to_words(os.urandom(24))
        words[5] &= 0x3  # keep within the 163-bit group order
        d = k163.words6_to_int(words)
        if d < 1 or d >= _LEGACY_SCALAR_LIMIT:
            continue
        if d.bit_length() < 82:  # firmware rejects very short scalars
            continue
        P = k163.point_mul(d, (k163.GX, k163.GY))
        if P is None:
            continue
        return d, P


def derive_session_key(shared: bytes, pairing_key: bytes) -> bytes:
    """session_key = shared[8:24] XOR pairing_key."""
    return bytes(a ^ b for a, b in zip(shared[8:24], pairing_key))


def build_response(nonce: bytes, pairing_key: bytes, session_key: bytes):
    """Build the [05] + enc1 + enc2 message."""
    enc1 = _aes_ecb_encrypt(pairing_key, nonce)
    enc2 = _aes_ecb_encrypt(session_key, nonce)
    return bytes([0x05]) + enc1 + enc2


async def authenticate(client, pairing_key: bytes, ctx, xh_start: int = 1):
    """Run the full handshake against a connected BleakClient.

    `ctx` must expose a ``frames`` list that incoming chunked-read
    notifications are appended to.

    Matches Gadgetbridge ``InitOperation2021``: one message with the client
    public key on endpoint ``0x0082``; there is no separate init message.
    Handles start at 1 because the encoder increments before the first write.

    Returns the derived session key on success.
    """
    d, client_pub = _new_keypair()
    pub_bytes = k163.pubkey_to_bytes(client_pub)

    # --- send public key ---
    ctx.frames.clear()
    await write_message(client, xh_start,
                        bytes([0x04, 0x02, 0x00, 0x02]) + pub_bytes,
                        tag=chunked.TAG_AUTH)
    await _sleep(3.5)

    payload = chunked.reassemble_first(ctx.frames)
    if not payload or not payload.startswith(b"\x10\x04\x01"):
        raise AuthError("unexpected auth response: %r" % (payload,))

    body = payload[3:]
    if len(body) < 64:
        raise AuthError("auth response too short: %d bytes" % len(body))

    nonce = body[:16]
    band_pub = k163.bytes_to_pubkey(body[16:64])
    if not k163.is_on_curve(band_pub):
        raise AuthError("band public key is not on sect163r2")

    # --- ECDH + response ---
    shared = k163.ecdh(d, band_pub)
    session_key = derive_session_key(shared, pairing_key)
    response = build_response(nonce, pairing_key, session_key)

    ctx.frames.clear()
    await write_message(client, xh_start + 1, response, tag=chunked.TAG_AUTH)
    await _sleep(2.5)

    final_payload = chunked.reassemble_first(ctx.frames)
    if not final_payload or not final_payload.startswith(b"\x10\x05"):
        raise AuthError("authentication rejected: %r" % (final_payload,))
    if len(final_payload) < 3 or final_payload[2] != 0x01:
        status = final_payload[2] if len(final_payload) >= 3 else None
        raise AuthError(
            "authentication rejected by the band (status %s); the pairing "
            "key is wrong"
            % ("0x%02x" % status if status is not None else "missing"))

    return session_key


async def _sleep(seconds):
    import asyncio
    await asyncio.sleep(seconds)

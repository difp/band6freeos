"""Legacy Huami authentication on characteristic ``0x0009``.

Gadgetbridge uses this path for the Mi Band 3/4/5/6 by default; the 2021
ECDH handshake on ``0x0016``/``0x0017`` is the optional "New Auth Protocol".
The band may expose both, so the client can try either one.

The Mi Band 4/5/6 use ``cryptFlags = 0x80``: the host asks for a random,
encrypts it with the 16-byte pairing key and sends it back.  There is no
ECDH and no session key; the band only reports success or failure.

Messages are plain characteristic writes/notifications, not chunked:

    host -> band   [0x82, authFlags, 0x02, 0x01, 0x00]   request random
    band -> host   [0x10, 0x82, 0x01] + random (16)
    host -> band   [0x83, authFlags] + AES-ECB(key, random)
    band -> host   [0x10, 0x83, 0x01]                    success

With ``cryptFlags = 0x00`` the exchange starts with ``[0x01, authFlags] +
key`` and the commands are ``0x02``/``0x03`` without the high bit.
"""

from __future__ import annotations

import asyncio

from .auth import AuthError, _aes_ecb_encrypt

UUID_AUTH = "00000009-0000-3512-2118-0009af100700"

AUTH_FLAGS = 0x00
CRYPT_FLAGS = 0x80
AUTH_RESPONSE = 0x10
AUTH_SUCCESS = 0x01
AUTH_FAIL = 0x04


def build_random_request(crypt_flags: int = CRYPT_FLAGS,
                         auth_flags: int = AUTH_FLAGS) -> bytes:
    command = 0x02 | crypt_flags
    if crypt_flags:
        return bytes([command, auth_flags, 0x02, 0x01, 0x00])
    return bytes([command, auth_flags])


def build_encrypted_response(encrypted: bytes,
                             crypt_flags: int = CRYPT_FLAGS,
                             auth_flags: int = AUTH_FLAGS) -> bytes:
    if len(encrypted) != 16:
        raise ValueError("encrypted random must be 16 bytes")
    return bytes([0x03 | crypt_flags, auth_flags]) + encrypted


def parse_response(raw: bytes, command: int) -> bytes | None:
    """Return a notification for ``command`` or ``None`` if it is unrelated."""

    if len(raw) < 3 or raw[0] != AUTH_RESPONSE:
        return None
    if (raw[1] & 0x0F) != (command & 0x0F):
        return None
    return raw


async def authenticate(client, pairing_key: bytes, timeout: float = 10.0,
                       crypt_flags: int = CRYPT_FLAGS,
                       auth_flags: int = AUTH_FLAGS) -> None:
    """Run the legacy handshake; raises ``AuthError`` on failure."""

    if len(pairing_key) != 16:
        raise ValueError("pairing key must be 16 bytes")

    queue: asyncio.Queue[bytes] = asyncio.Queue()

    def on_note(_char, data) -> None:
        queue.put_nowait(bytes(data))

    await client.start_notify(UUID_AUTH, on_note)
    try:
        if crypt_flags == 0:
            await _write(client, bytes([0x01, auth_flags]) + pairing_key)
            note = await _wait(queue, 0x01, timeout)
            if note[2] != AUTH_SUCCESS:
                raise AuthError(
                    f"band rejected the pairing key: status 0x{note[2]:02x}")

        await _write(client, build_random_request(crypt_flags, auth_flags))
        note = await _wait(queue, 0x02 | crypt_flags, timeout)
        if note[2] != AUTH_SUCCESS:
            raise AuthError(
                f"the band rejected the auth request (status 0x{note[2]:02x}); "
                "the pairing key is wrong or the band expects another "
                "protocol")
        if len(note) < 19:
            raise AuthError(
                f"unexpected random response: {note.hex(' ')}")
        nonce = note[3:19]

        encrypted = _aes_ecb_encrypt(pairing_key, nonce)
        await _write(client, build_encrypted_response(
            encrypted, crypt_flags, auth_flags))
        final = await _wait(queue, 0x03 | crypt_flags, timeout)
        if final[2] != AUTH_SUCCESS:
            raise AuthError(
                "authentication rejected (status 0x%02x); the pairing key "
                "is wrong" % final[2])
    finally:
        try:
            await client.stop_notify(UUID_AUTH)
        except Exception:
            pass


async def _wait(queue: asyncio.Queue[bytes], command: int,
                timeout: float) -> bytes:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise AuthError(
                f"timed out waiting for auth response 0x{command:02x}")
        raw = await asyncio.wait_for(queue.get(), remaining)
        note = parse_response(raw, command)
        if note is not None:
            return note


async def _write(client, data: bytes) -> None:
    response = True
    try:
        char = client.services.get_characteristic(UUID_AUTH)
        response = "write" in (char.properties or [])
    except Exception:
        pass
    await client.write_gatt_char(UUID_AUTH, data, response=response)

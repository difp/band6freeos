"""Tests for the BLE auth helpers and chunked framing."""

from __future__ import annotations

import asyncio
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.ble import auth, auth_legacy, chunked, k163  # noqa: E402


class AesTests(unittest.TestCase):
    def test_aes128_ecb_known_vector(self) -> None:
        # FIPS-197 example: key 000102...0f, plaintext 00112233...ff
        key = bytes(range(16))
        block = bytes.fromhex("00112233445566778899aabbccddeeff")
        expected = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(auth._aes_ecb_encrypt(key, block), expected)

    def test_rejects_wrong_sizes(self) -> None:
        with self.assertRaises(ValueError):
            auth._aes_ecb_encrypt(b"short", bytes(16))
        with self.assertRaises(ValueError):
            auth._aes_ecb_encrypt(bytes(16), bytes(8))

    def test_response_layout(self) -> None:
        response = auth.build_response(bytes(16), bytes(16), b"\x01" * 16)
        self.assertEqual(len(response), 33)
        self.assertEqual(response[0], 0x05)


class SessionKeyTests(unittest.TestCase):
    def test_xor_with_pairing_key(self) -> None:
        shared = bytes(range(24))
        pairing = b"\xff" * 16
        key = auth.derive_session_key(shared, pairing)
        self.assertEqual(key, bytes(b ^ 0xFF for b in shared[8:24]))


class ChunkedTests(unittest.TestCase):
    def test_round_trip_single_frame(self) -> None:
        frames = chunked.encode_frames(0x10, b"hello", tag=chunked.TAG_AUTH)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][1], 0x07)  # first and last
        self.assertEqual(
            chunked.reassemble_first(frames, tag_bytes=chunked.TAG_AUTH),
            b"hello",
        )

    def test_round_trip_multi_frame(self) -> None:
        payload = bytes(range(256))
        frames = chunked.encode_frames(0x20, payload, tag=chunked.TAG_DATA,
                                       mtu=23)
        self.assertGreater(len(frames), 1)
        self.assertEqual(frames[0][1] & 0x01, 0x01)
        self.assertEqual(frames[-1][1] & 0x06, 0x06)
        self.assertEqual(chunked.reassemble_first(frames), payload)

    def test_messages_are_separated(self) -> None:
        frames = chunked.encode_frames(1, b"one", mtu=23)
        frames += chunked.encode_frames(2, b"two", mtu=23)
        messages = chunked.decode_frames(frames)
        self.assertEqual([payload for _tag, payload in messages],
                         [b"one", b"two"])

    def test_empty_payload_has_no_frames(self) -> None:
        self.assertEqual(chunked.encode_frames(0, b""), [])


class LegacyAuthTests(unittest.TestCase):
    def test_random_request_for_miband6_flags(self) -> None:
        # Mi Band 6: cryptFlags 0x80, authFlags 0x00 (inherited from Mi Band 3)
        self.assertEqual(
            auth_legacy.build_random_request(0x80, 0x00),
            bytes([0x82, 0x00, 0x02, 0x01, 0x00]),
        )

    def test_random_request_without_crypt(self) -> None:
        self.assertEqual(
            auth_legacy.build_random_request(0x00, 0x08),
            bytes([0x02, 0x08]),
        )

    def test_encrypted_response_layout(self) -> None:
        response = auth_legacy.build_encrypted_response(b"\x42" * 16, 0x80, 0x00)
        self.assertEqual(len(response), 18)
        self.assertEqual(response[:2], bytes([0x83, 0x00]))

    def test_parse_accepts_command_high_bit(self) -> None:
        raw = bytes([0x10, 0x82, 0x01]) + bytes(16)
        self.assertIs(auth_legacy.parse_response(raw, 0x02), raw)

    def test_parse_ignores_other_commands(self) -> None:
        raw = bytes([0x10, 0x81, 0x01]) + bytes(16)
        self.assertIsNone(auth_legacy.parse_response(raw, 0x82))

    def test_parse_ignores_non_auth_frames(self) -> None:
        self.assertIsNone(auth_legacy.parse_response(bytes([0x11, 0x82, 0x01]), 0x82))


class NewAuthFrameTests(unittest.TestCase):
    def test_public_key_frame_matches_gadgetbridge_layout(self) -> None:
        # InitOperation2021: extended header, handle 1, type 0x0082, no init
        payload = bytes([0x04, 0x02, 0x00, 0x02]) + bytes(48)
        frames = chunked.encode_frames(1, payload, tag=chunked.TAG_AUTH, mtu=23)
        first = frames[0]
        self.assertEqual(first[0], 0x03)
        self.assertEqual(first[1], 0x01)          # first frame, not last
        self.assertEqual(first[2], 0x00)          # extended header marker
        self.assertEqual(first[3], 1)             # handle
        self.assertEqual(first[4], 0)             # frame count
        self.assertEqual(int.from_bytes(first[5:9], "little"), len(payload))
        self.assertEqual(first[9:11], bytes([0x82, 0x00]))
        self.assertEqual(
            chunked.reassemble_first(frames, tag_bytes=chunked.TAG_AUTH),
            payload,
        )


class FakeChunkedClient:
    """Collects chunked messages and answers the two auth requests."""

    def __init__(self, ctx, nonce: bytes, band_pub: bytes,
                 final_status: int = 0x01):
        self.ctx = ctx
        self.nonce = nonce
        self.band_pub = band_pub
        self.final_status = final_status
        self.frames: list[bytes] = []
        self.messages: list[tuple[int, bytes]] = []

    async def write_gatt_char(self, _char, frame, response=False):
        frame = bytes(frame)
        self.frames.append(frame)
        if not frame[1] & 0x06:
            return
        handle = frame[3]
        _tag, payload = chunked.decode_frames(self.frames)[-1]
        self.frames.clear()
        self.messages.append((handle, payload))
        if payload[0] == 0x04:
            self.ctx.frames.extend(chunked.encode_frames(
                handle, bytes([0x10, 0x04, 0x01]) + self.nonce + self.band_pub,
                tag=chunked.TAG_AUTH, mtu=23))
        elif payload[0] == 0x05:
            self.ctx.frames.extend(chunked.encode_frames(
                handle, bytes([0x10, 0x05, self.final_status]),
                tag=chunked.TAG_AUTH, mtu=23))


class NewAuthFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_handshake_matches_gadgetbridge(self) -> None:
        band_scalar, band_point = auth._new_keypair()
        nonce = bytes(range(16))
        band_pub = k163.pubkey_to_bytes(band_point)
        ctx = types.SimpleNamespace(frames=[])
        client = FakeChunkedClient(ctx, nonce, band_pub)
        pairing_key = bytes(range(16))

        original_sleep = auth._sleep

        async def no_sleep(_seconds):
            await asyncio.sleep(0)

        auth._sleep = no_sleep
        try:
            session_key = await auth.authenticate(
                client, pairing_key, ctx, xh_start=1)
        finally:
            auth._sleep = original_sleep

        self.assertEqual(len(client.messages), 2)
        first_handle, public_key = client.messages[0]
        second_handle, response = client.messages[1]
        self.assertEqual(first_handle, 1)
        self.assertEqual(second_handle, 2)
        self.assertEqual(public_key[:4], bytes([0x04, 0x02, 0x00, 0x02]))
        self.assertEqual(len(public_key), 52)
        self.assertEqual(response[0], 0x05)
        self.assertEqual(len(response), 33)

        client_point = k163.bytes_to_pubkey(public_key[4:])
        shared = k163.ecdh(band_scalar, client_point)
        self.assertEqual(
            session_key, auth.derive_session_key(shared, pairing_key))

    async def test_wrong_key_status_is_reported(self) -> None:
        _band_scalar, band_point = auth._new_keypair()
        ctx = types.SimpleNamespace(frames=[])
        client = FakeChunkedClient(
            ctx, bytes(16), k163.pubkey_to_bytes(band_point),
            final_status=0x07)

        async def no_sleep(_seconds):
            await asyncio.sleep(0)

        original_sleep = auth._sleep
        auth._sleep = no_sleep
        try:
            with self.assertRaises(auth.AuthError) as caught:
                await auth.authenticate(client, bytes(16), ctx, xh_start=1)
        finally:
            auth._sleep = original_sleep
        self.assertIn("0x07", str(caught.exception))
        self.assertIn("pairing key", str(caught.exception))


class CurveTests(unittest.TestCase):
    def test_generator_on_curve(self) -> None:
        self.assertTrue(k163.is_on_curve((k163.GX, k163.GY)))

    def test_pubkey_bytes_round_trip(self) -> None:
        point = k163.point_mul(0x1234567890ABCDEF, (k163.GX, k163.GY))
        raw = k163.pubkey_to_bytes(point)
        self.assertEqual(len(raw), 48)
        self.assertEqual(k163.bytes_to_pubkey(raw), point)

    def test_generated_keypair_is_valid(self) -> None:
        scalar, point = auth._new_keypair()
        self.assertTrue(1 <= scalar < auth._LEGACY_SCALAR_LIMIT)
        self.assertTrue(k163.is_on_curve(point))


if __name__ == "__main__":
    unittest.main()

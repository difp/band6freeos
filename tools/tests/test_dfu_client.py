"""Offline tests for the DFU client state machine.

A fake GATT client records writes and emits the notifications a real band
would send. No Bluetooth stack is involved and nothing leaves the process.
"""

from __future__ import annotations

import asyncio
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab import dfu  # noqa: E402
from miband6lab.ble import dfu_client  # noqa: E402
from miband6lab.huami import crc16_ccitt_false  # noqa: E402


class FakeGattClient:
    """Minimal BleakClient stand-in for the 2020 DFU flow."""

    def __init__(self, chunk_size: int = 512, reject_info: bool = False,
                 reject_validate: bool = False):
        self.chunk_size = chunk_size
        self.reject_info = reject_info
        self.reject_validate = reject_validate
        self.writes: list[tuple[str, bytes]] = []
        self.received = 0
        self.total = 0
        self.last_ack = 0
        self.checksum: bytes | None = None
        self.finalized = False
        self.rebooted = False
        self.owner: dfu_client.DfuClient | None = None

    # -- helpers ------------------------------------------------------
    def _emit(self, payload: bytes) -> None:
        assert self.owner is not None
        self.owner.queue.put_nowait(payload)

    # -- BleakClient API ---------------------------------------------
    async def write_gatt_char(self, char, payload: bytes, response=False):
        payload = bytes(payload)
        self.writes.append((str(char), payload))

        if str(char) == dfu_client.UUID_FIRMWARE_DATA:
            self.received += len(payload)
            if self.received >= self.total:
                self.last_ack = self.received
                self._emit(b"\x10\x03\x01")
            elif self.received - self.last_ack >= self.chunk_size:
                self.last_ack = self.received
                self._emit(bytes([0x10, 0xD4])
                           + struct.pack("<I", self.received))
            return

        command = payload[0]
        if command == dfu.CMD_REQUEST_PARAMETERS:
            self._emit(bytes([0x10, 0xD0, 0x01, 0x00])
                       + struct.pack("<H", self.chunk_size))
        elif command == dfu.CMD_SEND_FIRMWARE_INFO:
            self.total = struct.unpack_from("<I", payload, 2)[0]
            status = 0x03 if self.reject_info else 0x01
            self._emit(bytes([0x10, 0xD2, status]))
        elif command == dfu.CMD_START_TRANSFER:
            self._emit(bytes([0x10, 0xD3, 0x01]))
        elif command == dfu.CMD_FIRMWARE_CHECKSUM:
            self.checksum = payload[1:]
            offset = min(self.received, self.total)
            self._emit(bytes([0x10, 0xD4])
                       + struct.pack("<I", offset))
        elif command == dfu.CMD_COMPLETE_TRANSFER:
            status = 0x03 if self.reject_validate else 0x01
            self._emit(bytes([0x10, 0xD5, status]))
        elif command == dfu.CMD_FINALIZE_UPDATE:
            self.finalized = True
            self._emit(bytes([0x10, 0xD6, 0x01]))
        elif command == dfu.CMD_FIRMWARE_REBOOT:
            self.rebooted = True
            self._emit(bytes([0x10, 0x05, 0x01]))

    async def disconnect(self):
        pass


def make_client(fake: FakeGattClient, mtu: int = 23) -> dfu_client.DfuClient:
    client = dfu_client.DfuClient("00:00:00:00:00:00", bytes(16), mtu=mtu,
                                  timeout=2.0)
    client.client = fake
    fake.owner = client
    return client


class FakeMtuClient:
    def __init__(self, size: int = 23, fail: bool = False):
        self.mtu_size = size
        self.fail = fail
        self.acquired = False

    async def _acquire_mtu(self) -> None:
        self.acquired = True
        if self.fail:
            raise RuntimeError("no MTU")
        self.mtu_size = 247


class MtuTests(unittest.IsolatedAsyncioTestCase):
    async def test_acquires_bluez_mtu(self) -> None:
        fake = FakeMtuClient()
        self.assertEqual(await dfu_client._negotiated_mtu(fake), 247)
        self.assertTrue(fake.acquired)

    async def test_failure_keeps_reported_mtu(self) -> None:
        fake = FakeMtuClient(size=64, fail=True)
        self.assertEqual(await dfu_client._negotiated_mtu(fake), 64)

    async def test_plain_client_uses_its_mtu(self) -> None:
        class Plain:
            mtu_size = 185

        self.assertEqual(await dfu_client._negotiated_mtu(Plain()), 185)

    async def test_invalid_mtu_falls_back_to_23(self) -> None:
        class Plain:
            mtu_size = 0

        self.assertEqual(await dfu_client._negotiated_mtu(Plain()), 23)


class UpdateFlowTests(unittest.IsolatedAsyncioTestCase):
    def firmware(self) -> bytes:
        return bytes(range(256)) * 8  # 2048 bytes

    async def test_normal_flow_sends_validate(self) -> None:
        fake = FakeGattClient()
        client = make_client(fake)
        firmware = self.firmware()
        await client.update(firmware, skip_validate=False)

        commands = [payload[0] for _char, payload in fake.writes]
        self.assertEqual(commands[0], dfu.CMD_REQUEST_PARAMETERS)
        self.assertEqual(commands[1], dfu.CMD_SEND_FIRMWARE_INFO)
        self.assertEqual(commands[2], dfu.CMD_START_TRANSFER)
        self.assertIn(dfu.CMD_FIRMWARE_CHECKSUM, commands)
        self.assertIn(dfu.CMD_COMPLETE_TRANSFER, commands)
        self.assertIn(dfu.CMD_FINALIZE_UPDATE, commands)
        self.assertEqual(commands[-1], dfu.CMD_FIRMWARE_REBOOT)
        self.assertLess(commands.index(dfu.CMD_COMPLETE_TRANSFER),
                        commands.index(dfu.CMD_FINALIZE_UPDATE))
        self.assertTrue(fake.rebooted)
        self.assertEqual(
            fake.checksum,
            struct.pack("<H", crc16_ccitt_false(firmware)),
        )

    async def test_flag_does_not_change_wire_sequence(self) -> None:
        # Hardware, 1.0.6.20: D6 is ignored unless D5 ran first, so the
        # ``skip_validate`` flag must not remove D5 from the wire.
        sequences = []
        for flag in (False, True):
            fake = FakeGattClient()
            client = make_client(fake)
            await client.update(self.firmware(), skip_validate=flag)
            sequences.append([payload[0] for _char, payload in fake.writes])
            self.assertTrue(fake.finalized)
            self.assertTrue(fake.rebooted)

        self.assertEqual(sequences[0], sequences[1])
        self.assertIn(dfu.CMD_COMPLETE_TRANSFER, sequences[1])
        self.assertLess(sequences[1].index(dfu.CMD_COMPLETE_TRANSFER),
                        sequences[1].index(dfu.CMD_FINALIZE_UPDATE))

    async def test_validate_only_stops_before_finalize(self) -> None:
        fake = FakeGattClient()
        client = make_client(fake)
        note = await client.update(
            self.firmware(), skip_validate=True, validate_only=True)

        self.assertTrue(note.success)
        commands = [payload[0] for _char, payload in fake.writes]
        self.assertIn(dfu.CMD_COMPLETE_TRANSFER, commands)
        self.assertNotIn(dfu.CMD_FINALIZE_UPDATE, commands)
        self.assertNotIn(dfu.CMD_FIRMWARE_REBOOT, commands)
        self.assertFalse(fake.finalized)
        self.assertFalse(fake.rebooted)

    async def test_rejected_validate_stops_before_finalize(self) -> None:
        fake = FakeGattClient(reject_validate=True)
        client = make_client(fake)
        with self.assertRaises(dfu_client.DfuError):
            await client.update(
                self.firmware(), skip_validate=True, validate_only=True)

        commands = [payload[0] for _char, payload in fake.writes]
        self.assertIn(dfu.CMD_COMPLETE_TRANSFER, commands)
        self.assertNotIn(dfu.CMD_FINALIZE_UPDATE, commands)
        self.assertNotIn(dfu.CMD_FIRMWARE_REBOOT, commands)
        self.assertFalse(fake.finalized)

    async def test_rejected_info_raises(self) -> None:
        fake = FakeGattClient(reject_info=True)
        client = make_client(fake)
        with self.assertRaises(dfu_client.DfuError):
            await client.update(self.firmware(), skip_validate=True)

    async def test_all_data_is_sent_once(self) -> None:
        fake = FakeGattClient(chunk_size=512)
        client = make_client(fake)
        firmware = self.firmware()
        await client.update(firmware, skip_validate=True)
        data = b"".join(
            payload for char, payload in fake.writes
            if char == dfu_client.UUID_FIRMWARE_DATA
        )
        self.assertEqual(data, firmware)

    async def test_rejects_bad_key(self) -> None:
        with self.assertRaises(ValueError):
            dfu_client.DfuClient("x", b"short")

    async def test_rejects_empty_firmware(self) -> None:
        fake = FakeGattClient()
        client = make_client(fake)
        with self.assertRaises(ValueError):
            await client.update(b"", skip_validate=True)

    async def test_ble_target_without_path_is_the_address(self) -> None:
        self.assertEqual(dfu_client.ble_target("AA:BB:CC:DD:EE:FF"),
                         "AA:BB:CC:DD:EE:FF")
        self.assertEqual(
            dfu_client.ble_target("AA:BB:CC:DD:EE:FF", None),
            "AA:BB:CC:DD:EE:FF")


if __name__ == "__main__":
    unittest.main()

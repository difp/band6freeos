"""Offline tests for the read-only update preflight."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.ble import preflight  # noqa: E402
from miband6lab.ble.dfu_client import (  # noqa: E402
    UUID_FIRMWARE_CONTROL,
    UUID_FIRMWARE_DATA,
)

AUTH = "00000016-0000-3512-2118-0009af100700"


class FakeChar:
    def __init__(self, uuid: str):
        self.uuid = uuid


class FakeService:
    def __init__(self, *uuids: str):
        self.characteristics = [FakeChar(uuid) for uuid in uuids]


class FakeServices:
    def __init__(self, *services: FakeService):
        self.services = {index: service for index, service in enumerate(services)}


class FakeClient:
    def __init__(self, values: dict[str, bytes | Exception], *uuids: str):
        self.values = {key.lower(): value for key, value in values.items()}
        self.services = FakeServices(FakeService(*uuids))
        self.reads: list[str] = []

    async def read_gatt_char(self, uuid: str) -> bytes:
        self.reads.append(uuid.lower())
        value = self.values.get(uuid.lower())
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise KeyError(uuid)
        return value


def good_uuids() -> tuple[str, ...]:
    return (UUID_FIRMWARE_CONTROL, UUID_FIRMWARE_DATA, AUTH)


GOOD_VALUES = {
    preflight.BATTERY_LEVEL_UUID: b"\x54",
    preflight.MODEL_NUMBER_UUID: b"Mi Smart Band 6\x00",
    preflight.SERIAL_NUMBER_UUID: b"32093/40834829\x00",
    preflight.FIRMWARE_REVISION_UUID: b"1.0.6.20\x00",
    preflight.HARDWARE_REVISION_UUID: b"V0.0.0.0\x00",
    preflight.MANUFACTURER_UUID: b"Xiaomi\x00",
}


class CollectTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_battery_and_info(self) -> None:
        client = FakeClient(GOOD_VALUES, *good_uuids())
        report = await preflight.read_preflight(client, mtu=185)

        self.assertEqual(report.battery, 84)
        self.assertEqual(report.model, "Mi Smart Band 6")
        self.assertEqual(report.serial, "32093/40834829")
        self.assertEqual(report.firmware, "1.0.6.20")
        self.assertEqual(report.manufacturer, "Xiaomi")
        self.assertTrue(report.has_dfu_control)
        self.assertTrue(report.has_dfu_data)
        self.assertTrue(report.has_auth)
        self.assertTrue(report.ready)
        self.assertEqual(report.warnings, [])

    async def test_software_revision_fallback(self) -> None:
        values = dict(GOOD_VALUES)
        del values[preflight.FIRMWARE_REVISION_UUID]
        values[preflight.SOFTWARE_REVISION_UUID] = b"V1.0.6.20\x00"
        report = await preflight.read_preflight(
            FakeClient(values, *good_uuids()))
        self.assertEqual(report.firmware, "V1.0.6.20")

    async def test_only_reads(self) -> None:
        client = FakeClient(GOOD_VALUES, *good_uuids())
        await preflight.read_preflight(client)
        self.assertTrue(client.reads)
        self.assertFalse(hasattr(client, "writes"))

    async def test_low_battery_is_not_ready(self) -> None:
        values = dict(GOOD_VALUES)
        values[preflight.BATTERY_LEVEL_UUID] = b"\x0c"
        report = await preflight.read_preflight(
            FakeClient(values, *good_uuids()))
        self.assertEqual(report.battery, 12)
        self.assertFalse(report.ready)
        self.assertTrue(any("charge" in warning for warning in report.warnings))

    async def test_unreadable_battery_is_not_ready(self) -> None:
        values = dict(GOOD_VALUES)
        values[preflight.BATTERY_LEVEL_UUID] = RuntimeError("not permitted")
        report = await preflight.read_preflight(
            FakeClient(values, *good_uuids()))
        self.assertIsNone(report.battery)
        self.assertFalse(report.ready)
        self.assertTrue(any("not readable" in warning for warning in report.warnings))

    async def test_missing_dfu_data_is_not_ready(self) -> None:
        report = await preflight.read_preflight(
            FakeClient(GOOD_VALUES, UUID_FIRMWARE_CONTROL, AUTH))
        self.assertFalse(report.has_dfu_data)
        self.assertFalse(report.ready)
        self.assertTrue(any("incomplete" in warning for warning in report.warnings))

    async def test_legacy_auth_is_accepted(self) -> None:
        legacy = "00000009-0000-3512-2118-0009af100700"
        report = await preflight.read_preflight(FakeClient(
            GOOD_VALUES, UUID_FIRMWARE_CONTROL, UUID_FIRMWARE_DATA, legacy))
        self.assertTrue(report.has_auth)
        self.assertEqual(report.auth_path, "legacy 0x0009")
        self.assertTrue(report.ready)

    async def test_missing_auth_is_a_warning(self) -> None:
        report = await preflight.read_preflight(
            FakeClient(GOOD_VALUES, UUID_FIRMWARE_CONTROL, UUID_FIRMWARE_DATA))
        self.assertFalse(report.has_auth)
        self.assertTrue(any("authentication" in warning for warning in report.warnings))

    async def test_mtu_23_is_a_warning(self) -> None:
        report = await preflight.read_preflight(
            FakeClient(GOOD_VALUES, *good_uuids()), mtu=23)
        self.assertTrue(any("20-byte" in warning for warning in report.warnings))

    async def test_unreadable_info_does_not_fail(self) -> None:
        client = FakeClient(
            {preflight.BATTERY_LEVEL_UUID: b"\x54"}, *good_uuids())
        report = await preflight.read_preflight(client)
        self.assertIsNone(report.model)
        self.assertTrue(report.ready)


class FormatTests(unittest.TestCase):
    def test_report_shows_ready_and_warnings(self) -> None:
        report = preflight.PreflightReport(
            battery=12,
            has_dfu_control=True,
            has_dfu_data=True,
            has_auth=True,
            mtu=23,
        )
        preflight._add_warnings(report)
        text = preflight.format_report(report)
        self.assertIn("NOT ready", text)
        self.assertIn("battery is 12%", text)
        self.assertIn("20-byte", text)

    def test_uuid_collection_accepts_a_plain_list(self) -> None:
        class Collection(list):
            pass

        uuids = preflight.characteristic_uuids(
            Collection([FakeService(UUID_FIRMWARE_CONTROL)]))
        self.assertEqual(uuids, {UUID_FIRMWARE_CONTROL})


if __name__ == "__main__":
    unittest.main()

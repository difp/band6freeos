"""Read-only checks to run before a firmware update.

The preflight connects, reads the standard Battery Level and Device
Information characteristics, confirms that the DFU and authentication
characteristics exist, and reports warnings.  It never authenticates and
never writes anything, so it is safe to run while the pairing key is still
unknown.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import auth_legacy
from . import chunked
from .dfu_client import UUID_FIRMWARE_CONTROL, UUID_FIRMWARE_DATA

BATTERY_LEVEL_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
MODEL_NUMBER_UUID = "00002a24-0000-1000-8000-00805f9b34fb"
SERIAL_NUMBER_UUID = "00002a25-0000-1000-8000-00805f9b34fb"
FIRMWARE_REVISION_UUID = "00002a26-0000-1000-8000-00805f9b34fb"
SOFTWARE_REVISION_UUID = "00002a28-0000-1000-8000-00805f9b34fb"
HARDWARE_REVISION_UUID = "00002a27-0000-1000-8000-00805f9b34fb"
MANUFACTURER_UUID = "00002a29-0000-1000-8000-00805f9b34fb"

INFO_UUIDS = {
    "manufacturer": MANUFACTURER_UUID,
    "model": MODEL_NUMBER_UUID,
    "serial": SERIAL_NUMBER_UUID,
    "firmware": FIRMWARE_REVISION_UUID,
    "hardware": HARDWARE_REVISION_UUID,
}

#: Below this the band should be charged before a multi-minute transfer.
MIN_BATTERY = 30


@dataclass
class PreflightReport:
    battery: int | None = None
    manufacturer: str | None = None
    model: str | None = None
    serial: str | None = None
    firmware: str | None = None
    hardware: str | None = None
    has_dfu_control: bool = False
    has_dfu_data: bool = False
    has_auth: bool = False
    auth_path: str | None = None
    mtu: int | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        if not (self.has_dfu_control and self.has_dfu_data):
            return False
        # An unreadable battery is not a green light: a 2.3 MB transfer can
        # take tens of minutes, and a brown-out mid-write is the risk we are
        # trying to avoid.
        return self.battery is not None and self.battery >= MIN_BATTERY

    def lines(self) -> list[str]:
        def show(value):
            return "?" if value is None else str(value)

        battery = "unknown" if self.battery is None else f"{self.battery}%"
        out = [
            f"battery:   {battery}",
            f"model:     {show(self.model)}",
            f"firmware:  {show(self.firmware)}",
            f"serial:    {show(self.serial)}",
            f"hardware:  {show(self.hardware)}",
            f"DFU:       control={'yes' if self.has_dfu_control else 'NO'}, "
            f"data={'yes' if self.has_dfu_data else 'NO'}",
            f"auth:      {'yes' if self.has_auth else 'NO'}"
            + (f" ({self.auth_path})" if self.auth_path else ""),
            f"MTU:       {show(self.mtu)}",
        ]
        for warning in self.warnings:
            out.append(f"warning:   {warning}")
        out.append(
            "result:    ready for the official-image test"
            if self.ready
            else "result:    NOT ready"
        )
        return out


def _iter_services(collection) -> list:
    """Accept both a Bleak service collection and a plain list."""

    inner = getattr(collection, "services", None)
    if isinstance(inner, dict):
        return list(inner.values())
    if inner is not None:
        return list(inner)
    return list(collection or [])


def characteristic_uuids(collection) -> set[str]:
    uuids: set[str] = set()
    for service in _iter_services(collection):
        for char in getattr(service, "characteristics", []) or []:
            uuid = getattr(char, "uuid", char)
            uuids.add(str(uuid).lower())
    return uuids


async def _read_text(client, uuid: str) -> str | None:
    try:
        raw = await client.read_gatt_char(uuid)
    except Exception:
        return None
    if not raw:
        return None
    text = bytes(raw).decode("utf-8", "replace").strip("\x00 \t\r\n")
    return text or None


async def _read_battery(client) -> int | None:
    try:
        raw = await client.read_gatt_char(BATTERY_LEVEL_UUID)
    except Exception:
        return None
    if not raw:
        return None
    return bytes(raw)[0]


async def read_preflight(client, mtu: int | None = None) -> PreflightReport:
    uuids = characteristic_uuids(client.services)
    has_legacy = auth_legacy.UUID_AUTH in uuids
    has_new = chunked.UUID_CHUNKED_WRITE in uuids
    if has_legacy and has_new:
        auth_path = "legacy 0x0009 + new 0x0016/0x0017"
    elif has_legacy:
        auth_path = "legacy 0x0009"
    elif has_new:
        auth_path = "new 0x0016/0x0017"
    else:
        auth_path = None
    report = PreflightReport(
        battery=await _read_battery(client),
        has_dfu_control=UUID_FIRMWARE_CONTROL in uuids,
        has_dfu_data=UUID_FIRMWARE_DATA in uuids,
        has_auth=has_legacy or has_new,
        auth_path=auth_path,
        mtu=mtu,
    )
    for key, uuid in INFO_UUIDS.items():
        setattr(report, key, await _read_text(client, uuid))
    if report.firmware is None:
        # Mi Band 6 does not expose 0x2A26; the software revision (0x2A28)
        # carries the same V1.0.6.20 string.
        report.firmware = await _read_text(client, SOFTWARE_REVISION_UUID)
    _add_warnings(report)
    return report


def _add_warnings(report: PreflightReport) -> None:
    if report.battery is None:
        report.warnings.append(
            "battery level was not readable; charge the band before updating")
    elif report.battery < MIN_BATTERY:
        report.warnings.append(
            f"battery is {report.battery}% (below {MIN_BATTERY}%); charge it")
    if not report.has_dfu_control or not report.has_dfu_data:
        report.warnings.append(
            "the DFU service is incomplete; do not start an update")
    if not report.has_auth:
        report.warnings.append(
            "the authentication characteristic is missing; the update will fail")
    if report.auth_path and "+" in report.auth_path:
        report.warnings.append(
            "both auth paths are present; if legacy returns 0x07, use --auth new")
    if report.mtu is not None and report.mtu <= 23:
        report.warnings.append(
            "ATT MTU is 23 (20-byte packets); a 2.3 MB image will take a long time")


def format_report(report: PreflightReport) -> str:
    return "\n".join(report.lines())

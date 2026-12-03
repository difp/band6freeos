"""Huami 2020 DFU protocol (Mi Band 6).

This module is pure protocol logic: it builds the commands that
Gadgetbridge's ``UpdateFirmwareOperation2020`` writes to the firmware
control characteristic and parses the band's notifications.  It does not
talk to Bluetooth and it never writes to a device.

The normal vendor flow is::

    D0 request parameters      -> chunk size
    D2 firmware info           -> accepted / rejected
    D3 start transfer          -> accepted
    raw data packets           -> D4 progress, 0x03 checksum request
    04 <crc16>                 -> checksum
    D5 complete transfer       -> signature validation
    D6 finalize update         -> write image, update product header, reboot

The Mi Band 6 firmware checks ``HMFWSIGN`` itself in the handler for D5
(ECDSA secp256k1 over SHA-256, embedded public key).  D5 sets the updater
state to 3 only when the signature is valid, and D6 runs only in state 3.
Sending D6 without D5 is ignored, and an unsigned image is rejected by D5
(confirmed on hardware on 2026-11-28: ``status=0x43``).  ``skip_validate``
is therefore a host-side policy flag only; it does not change the bytes on
the wire.
"""

from __future__ import annotations

from dataclasses import dataclass
import struct

from .huami import crc16_ccitt_false, crc32


RESPONSE = 0x10
SUCCESS = 0x01

CMD_REQUEST_PARAMETERS = 0xD0
CMD_QUERY_STATUS = 0xD1
CMD_SEND_FIRMWARE_INFO = 0xD2
CMD_START_TRANSFER = 0xD3
CMD_UPDATE_PROGRESS = 0xD4
CMD_COMPLETE_TRANSFER = 0xD5
CMD_FINALIZE_UPDATE = 0xD6

CMD_FIRMWARE_START_DATA = 0x03
CMD_FIRMWARE_CHECKSUM = 0x04
CMD_FIRMWARE_REBOOT = 0x05

# The updater rejects an image when size + IVT offset exceeds this value
# (literal at payload 0x540a8 in firmware 1.0.6.20).
MAX_IMAGE_SPAN = 0x2FE000

FW_TYPE_FIRMWARE = 0
FW_TYPE_FONT = 1
FW_TYPE_RESOURCES = 2
FW_TYPE_GPS = 3
FW_TYPE_WATCHFACE = 8
FW_TYPE_APP = 8
FW_TYPE_FONT_LATIN = 11
FW_TYPE_CHANGELOG = 16
FW_TYPE_RESOURCES_COMPRESSED = 130

FW_TYPE_NAMES = {
    FW_TYPE_FIRMWARE: "firmware",
    FW_TYPE_FONT: "font",
    FW_TYPE_RESOURCES: "resources",
    FW_TYPE_GPS: "gps",
    FW_TYPE_WATCHFACE: "watchface/app",
    FW_TYPE_FONT_LATIN: "font-latin",
    FW_TYPE_CHANGELOG: "changelog",
    FW_TYPE_RESOURCES_COMPRESSED: "resources-compressed",
}


@dataclass
class DfuNotification:
    """A parsed notification from the firmware control characteristic."""

    raw: bytes
    response: int
    command: int
    status: int | None
    offset: int | None = None
    chunk_size: int | None = None

    @property
    def success(self) -> bool:
        if self.command == CMD_UPDATE_PROGRESS:
            return True
        return self.status == SUCCESS

    @property
    def is_progress(self) -> bool:
        return self.command == CMD_UPDATE_PROGRESS

    @property
    def is_checksum_request(self) -> bool:
        return self.command == CMD_FIRMWARE_START_DATA and self.success

    def describe(self) -> str:
        parts = [f"cmd=0x{self.command:02x}"]
        if self.status is not None:
            parts.append(f"status=0x{self.status:02x}")
        if self.offset is not None:
            parts.append(f"offset={self.offset}")
        if self.chunk_size is not None:
            parts.append(f"chunk={self.chunk_size}")
        if not self.success:
            parts.append("FAILED")
        return " ".join(parts)


def parse_notification(data: bytes) -> DfuNotification | None:
    """Parse one notification; return ``None`` for non-DFU frames."""

    raw = bytes(data)
    if len(raw) < 3 or raw[0] != RESPONSE:
        return None

    command = raw[1]
    if command == CMD_UPDATE_PROGRESS:
        if len(raw) < 6:
            return DfuNotification(raw=raw, response=raw[0], command=command,
                                   status=None, offset=None)
        offset = struct.unpack_from("<I", raw, 2)[0]
        return DfuNotification(raw=raw, response=raw[0], command=command,
                               status=None, offset=offset)

    status = raw[2]
    chunk_size = None
    if command == CMD_REQUEST_PARAMETERS and len(raw) >= 6:
        chunk_size = struct.unpack_from("<H", raw, 4)[0]
    return DfuNotification(raw=raw, response=raw[0], command=command,
                           status=status, chunk_size=chunk_size)


def build_request_parameters() -> bytes:
    return bytes([CMD_REQUEST_PARAMETERS])


def build_firmware_info(
    size: int,
    crc32_value: int,
    chunk_size: int,
    fw_type: int = FW_TYPE_FIRMWARE,
    mode: int = 0,
    index: int = 0,
    count: int = 1,
    total_size: int | None = None,
) -> bytes:
    """Build the D2 firmware-info command (19 bytes)."""

    if total_size is None:
        total_size = size
    return struct.pack(
        "<B B I I H B B B I",
        CMD_SEND_FIRMWARE_INFO,
        fw_type,
        size,
        crc32_value,
        chunk_size,
        mode,
        index,
        count,
        total_size,
    )


def build_start_transfer() -> bytes:
    return bytes([CMD_START_TRANSFER, 0x01])


def build_checksum(data: bytes) -> bytes:
    value = crc16_ccitt_false(data)
    return bytes([CMD_FIRMWARE_CHECKSUM]) + struct.pack("<H", value)


def build_complete_transfer() -> bytes:
    return bytes([CMD_COMPLETE_TRANSFER])


def build_finalize_update() -> bytes:
    return bytes([CMD_FINALIZE_UPDATE])


def build_reboot() -> bytes:
    return bytes([CMD_FIRMWARE_REBOOT])


def build_query_status() -> bytes:
    return bytes([CMD_QUERY_STATUS])


@dataclass
class DataBlock:
    offset: int
    packets: list[bytes]
    length: int

    @property
    def end(self) -> int:
        return self.offset + self.length


class DataPump:
    """Split a firmware image into the blocks the band expects.

    The band acknowledges a block of ``chunk_size`` bytes with a D4
    notification carrying the next offset.  Each block is written as
    several MTU-sized packets on the data characteristic.
    """

    def __init__(self, data: bytes, chunk_size: int, packet_size: int):
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if packet_size <= 0:
            raise ValueError("packet_size must be positive")
        self.data = data
        self.chunk_size = chunk_size
        self.packet_size = packet_size

    def block(self, offset: int) -> DataBlock | None:
        if offset < 0 or offset >= len(self.data):
            return None
        end = min(offset + self.chunk_size, len(self.data))
        block = self.data[offset:end]
        packets = [
            block[i:i + self.packet_size]
            for i in range(0, len(block), self.packet_size)
        ]
        return DataBlock(offset=offset, packets=packets, length=len(block))


def firmware_crc32(data: bytes) -> int:
    return crc32(data)


def flash_safety_issue(
    *,
    skip_validate: bool,
    signature_valid: bool | None,
    accept_brick_risk: bool,
) -> str | None:
    """Gate a write whose image has no valid Huami signature.

    ``skip_validate`` turns off the *host-side* signature check.  It does not
    change what the band receives: the wire sequence is still D5 then D6, and
    D5 itself rejects an unsigned image (verified on 1.0.6.20).  Such a write
    needs an explicit ``--accept-brick-risk``.
    """

    if not skip_validate:
        return None
    if signature_valid is True:
        return None
    if accept_brick_risk:
        return None
    return (
        "refusing to write an image with no valid Huami signature while the "
        "host check is skipped; pass --accept-brick-risk to override"
    )


def check_updater_limits(data: bytes) -> list[str]:
    """Apply the checks the band's image-header writer performs.

    Mirrors the Qq branch at payload ``0x54020`` in firmware 1.0.6.20:
    the file must start with ``Qq`` and ``size + IVT offset`` must not
    exceed ``0x2FE000``.
    """

    issues: list[str] = []
    if len(data) < 0x22:
        return ["file is too short for a Qq header"]
    if data[:2] != b"Qq":
        issues.append("updater: bad Qq magic")
        return issues
    size = struct.unpack_from("<I", data, 2)[0]
    ivt = struct.unpack_from("<I", data, 0x1E)[0]
    span = size + ivt
    if span > MAX_IMAGE_SPAN:
        issues.append(
            f"updater: size 0x{size:x} + IVT 0x{ivt:x} = 0x{span:x} "
            f"> max 0x{MAX_IMAGE_SPAN:x}"
        )
    if len(data) < ivt + size:
        issues.append(
            f"updater: file ends before payload (needs 0x{ivt + size:x}, "
            f"has 0x{len(data):x})"
        )
    return issues


def summary(size: int, crc32_value: int, chunk_size: int, fw_type: int) -> str:
    name = FW_TYPE_NAMES.get(fw_type, f"type-{fw_type}")
    text = f"{name}: {size} bytes, crc32 0x{crc32_value:08x}"
    if chunk_size:
        text += f", chunk {chunk_size} bytes"
    return text

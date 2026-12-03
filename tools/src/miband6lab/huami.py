"""Huami image helpers for Xiaomi Mi Band 6.

The formats here are derived from Gadgetbridge's MiBand6FirmwareInfo and the
public watchface-js model for UIHH_MIBAND. They are intentionally conservative:
unknown files are reported as UNKNOWN instead of guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
import struct
import zlib


class ImageType(str, Enum):
    FIRMWARE = "firmware"
    RESOURCES = "resources"
    WATCHFACE = "watchface"
    UNKNOWN = "unknown"


# MiBand6FirmwareInfo.FW_HEADER
MB6_FW_HEADER = bytes.fromhex("310000000000000000009ce37d5c0004")
MB6_FW_HEADER_OFFSET = 16

# UIHH watchface header length from watchface-js models/fileTypes/UIHH_MIBAND.json.
# The file starts with "UIHH", version byte, then a fixed header. The two uint32
# fields at the end are written by the packer on every real file.
UIHH_HEADER_LEN = 87
UIHH_PARAM_BUFFER_SIZE_OFF = UIHH_HEADER_LEN - 8
UIHH_PARAMS_INFO_SIZE_OFF = UIHH_HEADER_LEN - 4

RES_HEADERS = (b"HMRES", b"NERES")
WATCHFACE_HEADER = b"UIHH"
PRODUCT_STRINGS = (b"Mi Smart Band 6", b"Mi Smart Band 6 NFC")

# Older firmware stores the version after a compiled-in "%d.%d.%d" marker. The
# exact byte sequence is from Gadgetbridge's searchFirmwareVersion().
_VERSION_MARKER = bytes.fromhex("5625642e25642e25642e256400000000")

# 1.0.6.20 (the current public firmware) no longer has four NULs after that
# marker. It stores "1.0.6.20\0" as a plain C string near the start of the
# payload instead, so fall back to a string scan after the container header.
_VERSION_STRING_RE = re.compile(rb"(?<![\d.])([1-9]\d{0,2}(?:\.\d{1,3}){3})\x00")
_VERSION_SCAN_START = 0x400
_VERSION_SCAN_PREFERRED_END = 0x2000


def crc16_ccitt_false(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE, as used by Gadgetbridge's getCRC16()."""
    for byte in data:
        crc = ((crc >> 8) | (crc << 8)) & 0xFFFF
        crc ^= byte
        crc ^= (crc & 0xFF) >> 4
        crc ^= (crc << 12) & 0xFFFF
        crc ^= ((crc & 0xFF) << 5) & 0xFFFF
    return crc & 0xFFFF


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def _valid_version(text: bytes) -> bool:
    parts = text.split(b".")
    return len(parts) == 4 and all(part.isdigit() and int(part) <= 999 for part in parts)


def _scan_version_string(data: bytes, start: int, end: int) -> str | None:
    for match in _VERSION_STRING_RE.finditer(data, start, end):
        text = match.group(1)
        if _valid_version(text):
            return text.decode("ascii")
    return None


def find_version(data: bytes) -> str | None:
    """Return the firmware version as an ASCII string.

    Two layouts are known:

    * older images put the version after the ``V%d.%d.%d.%d`` marker
      (Gadgetbridge's ``searchFirmwareVersion``);
    * 1.0.6.20 and later store it as a normal ``1.2.3.4\\0`` C string near the
      start of the payload.

    The container version (``1.0.0.1`` at offset 0x0A in a Huami ``.fw``) is
    deliberately skipped, because it is not the firmware version.
    """
    pos = _find_32bit_aligned(data, _VERSION_MARKER)
    if pos >= 0:
        start = pos + len(_VERSION_MARKER)
        raw = data[start : start + 8]
        text = raw.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        if text:
            return text

    if len(data) <= _VERSION_SCAN_START:
        return None

    preferred_end = min(len(data), _VERSION_SCAN_PREFERRED_END)
    return _scan_version_string(data, _VERSION_SCAN_START, preferred_end) or \
        _scan_version_string(data, _VERSION_SCAN_START, len(data))


def find_product(data: bytes) -> str | None:
    """Return the product string, requiring the 4-byte alignment Huami uses."""
    for needle in PRODUCT_STRINGS:
        pos = _find_32bit_aligned(data, needle + b"\x00")
        if pos >= 0:
            return needle.decode("ascii")
    return None


def _find_32bit_aligned(data: bytes, needle: bytes) -> int:
    start = 0
    while True:
        pos = data.find(needle, start)
        if pos < 0:
            return -1
        if pos % 4 == 0:
            return pos
        start = pos + 1


@dataclass
class WatchfaceHeader:
    version: int
    header_len: int
    parameter_buffer_size: int | None
    parameters_info_size: int | None
    notes: list[str] = field(default_factory=list)


@dataclass
class HuamiImage:
    size: int
    type: ImageType
    version: str | None = None
    resource_version: int | None = None
    product: str | None = None
    crc16: int | None = None
    crc32: int | None = None
    header_offset: int | None = None
    watchface: WatchfaceHeader | None = None
    notes: list[str] = field(default_factory=list)


def parse_watchface_header(data: bytes) -> WatchfaceHeader:
    if not data.startswith(WATCHFACE_HEADER) or len(data) < 5:
        raise ValueError("not a UIHH watchface")
    version = data[4]
    notes: list[str] = []
    param_size = None
    info_size = None
    if len(data) >= UIHH_HEADER_LEN:
        param_size = struct.unpack_from("<I", data, UIHH_PARAM_BUFFER_SIZE_OFF)[0]
        info_size = struct.unpack_from("<I", data, UIHH_PARAMS_INFO_SIZE_OFF)[0]
        if param_size == 0 and info_size == 0:
            notes.append("header size fields are zero; file may be truncated or use another layout")
    else:
        notes.append("file shorter than the 87-byte UIHH header")
    return WatchfaceHeader(version, UIHH_HEADER_LEN, param_size, info_size, notes)


def describe(data: bytes) -> HuamiImage:
    """Detect and describe a Huami image in memory."""
    img = HuamiImage(size=len(data), type=ImageType.UNKNOWN)
    img.crc16 = crc16_ccitt_false(data)
    img.crc32 = crc32(data)

    if len(data) >= 5 and data.startswith(WATCHFACE_HEADER) and data[4] in (1, 2):
        img.type = ImageType.WATCHFACE
        img.header_offset = 0
        img.watchface = parse_watchface_header(data)
        return img

    if any(data.startswith(h) for h in RES_HEADERS) or any(
        data[off : off + 5] in RES_HEADERS for off in (0x9, 0xD)
    ):
        img.type = ImageType.RESOURCES
        for off in (0, 0x9, 0xD):
            if data[off : off + 5] in RES_HEADERS:
                img.header_offset = off
                break
        if img.header_offset is not None and len(data) > img.header_offset + 5:
            img.resource_version = data[img.header_offset + 5]
        return img

    if len(data) >= MB6_FW_HEADER_OFFSET + len(MB6_FW_HEADER):
        if data[MB6_FW_HEADER_OFFSET : MB6_FW_HEADER_OFFSET + len(MB6_FW_HEADER)] == MB6_FW_HEADER:
            img.type = ImageType.FIRMWARE
            img.header_offset = MB6_FW_HEADER_OFFSET
            img.version = find_version(data)
            img.product = find_product(data)
            if img.product is None:
                img.notes.append("Mi Band 6 product string not found; header may be from another model")
            return img

    # Some dumps are a raw flash image, not a single .fw. Look for the product
    # string anyway and leave the type unknown.
    img.product = find_product(data)
    if img.product:
        img.notes.append("product string found, but no single-image header at offset 0")
    return img


def format_human(img: HuamiImage) -> str:
    lines = [
        f"type:      {img.type.value}",
        f"size:      {img.size} bytes",
    ]
    if img.version:
        lines.append(f"version:   {img.version}")
    if img.resource_version is not None:
        lines.append(f"res ver:   {img.resource_version}")
    if img.product:
        lines.append(f"product:   {img.product}")
    if img.header_offset is not None:
        lines.append(f"header at: 0x{img.header_offset:x}")
    if img.crc16 is not None:
        lines.append(f"crc16:     0x{img.crc16:04x} ({img.crc16})")
    if img.crc32 is not None:
        lines.append(f"crc32:     0x{img.crc32:08x}")
    if img.watchface:
        wf = img.watchface
        lines.append(f"watchface: UIHH v{wf.version}, header {wf.header_len} bytes")
        if wf.parameter_buffer_size is not None:
            lines.append(f"  param buffer: {wf.parameter_buffer_size}")
        if wf.parameters_info_size is not None:
            lines.append(f"  params info:  {wf.parameters_info_size}")
        for note in wf.notes:
            lines.append(f"  note: {note}")
    for note in img.notes:
        lines.append(f"note:      {note}")
    return "\n".join(lines)

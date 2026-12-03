"""Huami ``.fw`` container inspection.

A Mi Band 6 ``.fw`` file is a DA1469x ``Qq`` image followed by a Huami
``HMFWSIGN`` trailer::

    0x0000  "Qq" image header (0x400 bytes)
    0x0400  application payload (image.size bytes)
    ....    "HMFWSIGN" trailer (32-byte header + 64-byte signature)

The outer image header has empty security/device-admin sections. The signature
is in the Huami trailer, not in the DA1469x security TLV. It is ECDSA over
secp256k1 with SHA-256, raw ``r || s``, covering the file up to and including
the 32-byte ``HMFWSIGN`` header. The key was recovered from the updater; see
``docs/signature-and-bypass.md``. This module verifies but never forges.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct

from .da1469x import ImageHeader, parse_image_header
from .huami import find_version
from . import secp256k1


HMFWSIGN_MAGIC = b"HMFWSIGN"
HMFWSIGN_HEADER_LEN = 32
HMFWSIGN_SIGNATURE_LEN = 64
HMFWSIGN_TOTAL_LEN = HMFWSIGN_HEADER_LEN + HMFWSIGN_SIGNATURE_LEN


@dataclass
class HmFwSign:
    offset: int
    signature_type: int
    image_size: int
    flags: int
    version: str | None
    aux_version: str | None
    short_field: int
    reserved: int
    signature: bytes

    @property
    def signature_len(self) -> int:
        return len(self.signature)


@dataclass
class HuamiFwReport:
    size: int
    image: ImageHeader | None = None
    trailer: HmFwSign | None = None
    firmware_version: str | None = None
    signature_valid: bool | None = None
    notes: list[str] = field(default_factory=list)


def _packed_version(value: int) -> str:
    return f"{(value >> 24) & 0xFF}.{(value >> 16) & 0xFF}.{(value >> 8) & 0xFF}.{value & 0xFF}"


def parse_hmfwsign(data: bytes, offset: int) -> HmFwSign | None:
    if offset < 0 or offset + HMFWSIGN_TOTAL_LEN > len(data):
        return None
    if data[offset : offset + 8] != HMFWSIGN_MAGIC:
        return None

    signature_type = struct.unpack_from("<H", data, offset + 8)[0]
    image_size = struct.unpack_from("<I", data, offset + 10)[0]
    flags = struct.unpack_from("<I", data, offset + 14)[0]
    version_raw = struct.unpack_from("<I", data, offset + 18)[0]
    aux_raw = struct.unpack_from("<I", data, offset + 22)[0]
    short_field = struct.unpack_from("<H", data, offset + 26)[0]
    reserved = struct.unpack_from("<I", data, offset + 28)[0]
    signature = data[offset + HMFWSIGN_HEADER_LEN : offset + HMFWSIGN_TOTAL_LEN]

    return HmFwSign(
        offset=offset,
        signature_type=signature_type,
        image_size=image_size,
        flags=flags,
        version=_packed_version(version_raw),
        aux_version=_packed_version(aux_raw),
        short_field=short_field,
        reserved=reserved,
        signature=signature,
    )


def parse_fw(data: bytes) -> HuamiFwReport:
    report = HuamiFwReport(size=len(data))
    report.image = parse_image_header(data, 0)
    if report.image is None:
        report.notes.append("no Qq image header at offset 0")
        return report

    image = report.image
    if image.payload_offset is None:
        report.notes.append("image has no payload offset")
        return report

    payload_end = image.payload_offset + image.size
    report.firmware_version = find_version(data)
    report.trailer = parse_hmfwsign(data, payload_end)
    if report.trailer is None:
        report.notes.append(f"no HMFWSIGN trailer at 0x{payload_end:x}")
        return report

    trailer = report.trailer
    if image.crc_ok is False:
        report.notes.append("Qq payload CRC32 does not match")
    if trailer.image_size != payload_end:
        report.notes.append(
            f"HMFWSIGN image_size 0x{trailer.image_size:x} != trailer offset 0x{payload_end:x}"
        )
    if trailer.signature_type != 0x20:
        report.notes.append(f"unexpected signature type 0x{trailer.signature_type:x}")
    if trailer.signature_len != HMFWSIGN_SIGNATURE_LEN:
        report.notes.append(f"unexpected signature length {trailer.signature_len}")
    signed_end = trailer.offset + HMFWSIGN_HEADER_LEN
    report.signature_valid = secp256k1.verify(data[:signed_end], trailer.signature)
    if not report.signature_valid:
        report.notes.append(
            "HMFWSIGN signature does not verify against the Huami public key"
        )
    return report


def format_report(report: HuamiFwReport) -> str:
    lines = [f"file:      {report.size} bytes"]
    if report.firmware_version:
        lines.append(f"firmware:  {report.firmware_version}")

    image = report.image
    if image:
        crc = "unchecked" if image.crc_ok is None else ("ok" if image.crc_ok else "BAD")
        lines.append(
            f"container: Qq header at 0x{image.offset:x}, header version {image.version or '?'}, "
            f"payload 0x{image.payload_offset or 0:x}+{image.size}, crc32 {crc}"
        )
        for section in image.sections:
            lines.append(f"  section {section.name} len={section.length}")

    trailer = report.trailer
    if trailer:
        lines.append(f"signature: HMFWSIGN at 0x{trailer.offset:x}")
        lines.append(f"  image size:      0x{trailer.image_size:x}")
        lines.append(f"  signature type:  0x{trailer.signature_type:x}")
        lines.append(f"  flags:           0x{trailer.flags:x}")
        lines.append(f"  version:         {trailer.version}")
        lines.append(f"  aux version:     {trailer.aux_version}")
        lines.append(f"  short field:     {trailer.short_field}")
        lines.append(f"  reserved:        0x{trailer.reserved:08x}")
        lines.append(f"  signature bytes: {trailer.signature_len}")
        if report.signature_valid is None:
            status = "unknown"
        else:
            status = "valid" if report.signature_valid else "INVALID"
        lines.append(f"  signature check: {status} (ECDSA secp256k1 / SHA-256)")

    for note in report.notes:
        lines.append(f"note: {note}")
    return "\n".join(lines)

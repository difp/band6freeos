"""Build and patch DA1469x ``Qq`` images for the Mi Band 6.

The Mi Band 6 application image is a DA1469x ``Qq`` container:

    0x0000  "Qq"
    0x0002  payload size (u32 LE)
    0x0006  payload CRC32 (u32 LE)
    0x000A  container version, 16 bytes
    0x001A  timestamp (u32 LE)
    0x001E  IVT offset (u32 LE), normally 0x400
    0x0022  0xAA22 section, length 0
    0x0026  0xAA44 section, length 0
    0x0400  payload (IVT + code)

The CRC32 covers the payload starting at the IVT offset.

The official Huami file additionally has a 96-byte ``HMFWSIGN`` trailer.
The bootloader is not known to require it; the DFU updater only checks it
in the ``validate`` command.  ``patch_version`` keeps the trailer in place
and updates its version field, but the signature becomes invalid.  That is
fine for the protocol bypass and is exactly what the first hardware test
must establish.
"""

from __future__ import annotations

from dataclasses import dataclass
import struct

from .da1469x import IMAGE_MAGIC, DEFAULT_IVT_OFFSET, parse_image_header
from .fw import HMFWSIGN_MAGIC, HMFWSIGN_TOTAL_LEN
from .huami import crc32, find_version


HEADER_SIZE = 0x400


@dataclass
class BuiltImage:
    data: bytes
    version: str
    payload_size: int
    crc32_value: int

    def __bytes__(self) -> bytes:
        return self.data


def _packed_version(version: str) -> int:
    parts = version.split(".")
    if len(parts) != 4:
        raise ValueError("version must have four numeric parts, e.g. 1.0.6.20")
    try:
        a, b, c, d = (int(p) for p in parts)
    except ValueError as exc:
        raise ValueError("version parts must be numeric") from exc
    if not all(0 <= v <= 0xFF for v in (a, b, c, d)):
        raise ValueError("version parts must be in 0..255")
    return (a << 24) | (b << 16) | (c << 8) | d


def _version_field(version: str) -> bytes:
    """Encode the free-form 16-byte version field of a ``Qq`` header."""
    try:
        raw = version.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("version must be ASCII") from exc
    if len(raw) > 16:
        raise ValueError("version must be at most 16 characters")
    return raw.ljust(16, b"\x00")


def build_image(
    payload: bytes,
    version: str = "1.0.0.1",
    timestamp: int = 0,
    ivt_offset: int = DEFAULT_IVT_OFFSET,
    header_size: int = HEADER_SIZE,
) -> BuiltImage:
    """Wrap a raw IVT+code payload into a ``Qq`` image.

    ``payload`` must already start with the interrupt vector table.  The
    returned file can be written by the DFU tool as-is.  ``version`` is the
    free-form 16-byte container version, not the Huami firmware version.
    """

    if len(payload) < 8:
        raise ValueError("payload is too small to contain an IVT")
    if ivt_offset < 0x22:
        raise ValueError("ivt_offset is inside the image header")
    if header_size < ivt_offset:
        raise ValueError("header_size must be >= ivt_offset")
    if header_size < 0x400:
        header_size = 0x400

    version_field = _version_field(version)
    header = bytearray()
    header += IMAGE_MAGIC
    header += struct.pack("<I", len(payload))
    header += struct.pack("<I", crc32(payload))
    header += version_field
    header += struct.pack("<I", timestamp & 0xFFFFFFFF)
    header += struct.pack("<I", ivt_offset)
    header += b"\xAA\x22\x00\x00"
    header += b"\xAA\x44\x00\x00"
    if len(header) > header_size:
        raise ValueError("header does not fit before the IVT")
    header += b"\xFF" * (header_size - len(header))

    data = bytes(header) + bytes(payload)
    return BuiltImage(
        data=data,
        version=version,
        payload_size=len(payload),
        crc32_value=crc32(payload),
    )


def _image_parts(data: bytes) -> tuple[int, int, int]:
    image = parse_image_header(data, 0)
    if image is None:
        raise ValueError("not a Qq image")
    if image.payload_offset is None:
        raise ValueError("image has no payload offset")
    return image.payload_offset, image.size, image.ivt_offset


def patch_version(data: bytes, new_version: str) -> bytes:
    """Replace the firmware version string and repair the payload CRC32.

    The old and new version strings must have the same length.  Every
    occurrence of the old string in the payload is replaced, and the
    ``HMFWSIGN`` trailer version field is updated when present.  The
    trailer signature is left untouched and therefore becomes invalid.
    """

    _packed_version(new_version)
    payload_offset, size, _ivt = _image_parts(data)
    payload = bytearray(data[payload_offset:payload_offset + size])
    old_version = find_version(data)
    if old_version is None:
        raise ValueError("could not find the firmware version string")
    if len(old_version) != len(new_version):
        raise ValueError(
            f"new version must be {len(old_version)} characters, "
            f"got {len(new_version)}"
        )

    old_bytes = old_version.encode("ascii")
    new_bytes = new_version.encode("ascii")
    count = payload.count(old_bytes)
    if count == 0:
        raise ValueError("version string not present in payload")
    payload = payload.replace(old_bytes, new_bytes)

    out = bytearray(data)
    out[payload_offset:payload_offset + size] = payload
    struct.pack_into("<I", out, 6, crc32(bytes(payload)))

    trailer_offset = payload_offset + size
    if (trailer_offset + HMFWSIGN_TOTAL_LEN <= len(out)
            and out[trailer_offset:trailer_offset + 8] == HMFWSIGN_MAGIC):
        struct.pack_into("<I", out, trailer_offset + 0x12, _packed_version(new_version))

    return bytes(out)


def strip_hmfwsign(data: bytes) -> bytes:
    """Remove the 96-byte Huami trailer, if it is present."""

    payload_offset, size, _ivt = _image_parts(data)
    trailer_offset = payload_offset + size
    if (trailer_offset + HMFWSIGN_TOTAL_LEN == len(data)
            and data[trailer_offset:trailer_offset + 8] == HMFWSIGN_MAGIC):
        return data[:trailer_offset]
    return data


def payload_bytes(data: bytes) -> bytes:
    payload_offset, size, _ivt = _image_parts(data)
    return data[payload_offset:payload_offset + size]


def validate(data: bytes) -> list[str]:
    """Return structural problems; an empty list means the file looks sane."""

    issues: list[str] = []
    image = parse_image_header(data, 0)
    if image is None:
        return ["no Qq image header at offset 0"]
    if image.crc_ok is False:
        issues.append("payload CRC32 does not match the header")
    if image.payload_offset is None:
        issues.append("image has no payload offset")
    elif image.payload_offset + image.size > len(data):
        issues.append("payload extends past the end of the file")
    if image.ivt_offset != image.payload_offset:
        issues.append(
            f"IVT offset 0x{image.ivt_offset:x} != payload offset "
            f"0x{image.payload_offset:x}"
        )
    if not data.startswith(IMAGE_MAGIC):
        issues.append("bad image magic")
    return issues

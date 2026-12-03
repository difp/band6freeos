"""DA1469x product/image header parsing.

Layouts follow the public DA1469x datasheet and ezFlashCLI's reference
implementation:

  product header: "Pp" (2) | active (u32 LE) | update (u32 LE) |
                  burstcmda (u32 LE) | burstcmdb (u32 LE) |
                  0xAA11 (u16 BE) | config length (u16 LE) | config |
                  CRC16 (u16 LE) | padding to 0x1000

  image header:   "Qq" (2) | size (u32 LE) | CRC32 (u32 LE) |
                  version (16) | timestamp (u32 LE) | IVT offset (u32 LE) |
                  TLV sections (type u16 LE, length u16 LE, payload)

The CRC16 is CRC-16/CCITT-FALSE over the header up to (not including) the CRC.
The image CRC32 covers the payload at image_offset + IVT offset.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import struct

from .huami import crc16_ccitt_false, crc32


PRODUCT_MAGIC = b"Pp"
IMAGE_MAGIC = b"Qq"
LEGACY_IMAGE_MAGIC = b"\x70\x51\xaa\x01"
PRODUCT_HEADER_SIZE = 0x1000
DEFAULT_IVT_OFFSET = 0x400

SECTION_NAMES = {
    b"\xaa\x22": "security",
    b"\xaa\x33": "signature",
    b"\xaa\x44": "device_admin",
    b"\xaa\x55": "key_revocation",
}

HUAMI_MARKERS = (
    b"Mi Smart Band 6",
    b"HMFWSIGN",
    b"UIHH",
    b"HMRES",
    b"NERES",
    b"HMDIAL",
    b"HMZK",
    b"NEZK",
)


@dataclass
class ProductHeader:
    offset: int
    active_address: int
    update_address: int
    burstcmda: int
    burstcmdb: int
    config_type: int
    config_length: int
    config: bytes
    crc_stored: int
    crc_calculated: int
    crc_ok: bool
    header_size: int = PRODUCT_HEADER_SIZE


@dataclass
class ImageSection:
    offset: int
    type_bytes: bytes
    name: str
    length: int
    payload: bytes


@dataclass
class ImageHeader:
    offset: int
    size: int
    crc_stored: int
    crc_calculated: int | None
    crc_ok: bool | None
    version: str
    timestamp: int
    ivt_offset: int
    sections: list[ImageSection] = field(default_factory=list)
    header_len: int = 0
    payload_offset: int | None = None


@dataclass
class FlashAnalysis:
    size: int
    product_headers: list[ProductHeader] = field(default_factory=list)
    images: list[ImageHeader] = field(default_factory=list)
    marker_hits: dict[str, list[int]] = field(default_factory=dict)
    high_entropy_blocks: list[int] = field(default_factory=list)
    erased_blocks: list[int] = field(default_factory=list)


@dataclass
class FlashProfile:
    """QSPI flash parameters used by the DA1469x product header."""

    name: str
    burstcmda: int
    burstcmdb: int
    write_config: bytes
    size: int


# Values from Renesas ezFlashCLI 1.0.29 ``flash_database.json``.
FLASH_PROFILES: dict[str, FlashProfile] = {
    "W25Q256JW": FlashProfile(
        name="W25Q256JW",
        burstcmda=0xA8A500EB,
        burstcmdb=0x00000066,
        write_config=bytes([0x31, 0x02, 0x07]),
        size=32 * 1024 * 1024,
    ),
    "W25Q128JW": FlashProfile(
        name="W25Q128JW",
        burstcmda=0xA820F0EB,
        burstcmdb=0x00000026,
        write_config=bytes([0x31, 0x02, 0x07]),
        size=16 * 1024 * 1024,
    ),
}


def build_product_header(
    active_address: int,
    update_address: int = 0,
    *,
    flash: str | FlashProfile | None = None,
    burstcmda: int | None = None,
    burstcmdb: int | None = None,
    write_config: bytes | None = None,
    header_size: int = PRODUCT_HEADER_SIZE,
) -> bytes:
    """Build a 4 KB ``Pp`` product header.

    The flash parameters default to the Mi Band 6 part (``W25Q256JW``) and
    can be overridden.  The CRC16 is CRC-16/XMODEM, the same variant
    ``ezFlashCLI`` uses.
    """

    if active_address < 0 or active_address > 0xFFFFFFFF:
        raise ValueError("active address must fit in 32 bits")
    if update_address < 0 or update_address > 0xFFFFFFFF:
        raise ValueError("update address must fit in 32 bits")

    if flash is not None:
        profile = FLASH_PROFILES[flash] if isinstance(flash, str) else flash
        burstcmda = profile.burstcmda if burstcmda is None else burstcmda
        burstcmdb = profile.burstcmdb if burstcmdb is None else burstcmdb
        write_config = profile.write_config if write_config is None else write_config
    if burstcmda is None or burstcmdb is None:
        raise ValueError("provide a flash profile or both burst register values")
    if write_config is None:
        write_config = b""

    if len(write_config) > 0xFFFF:
        raise ValueError("write config is too long")
    if header_size < 0x1000:
        raise ValueError("header_size must be at least 0x1000")

    header = bytearray()
    header += PRODUCT_MAGIC
    header += struct.pack("<II", active_address, update_address)
    header += struct.pack("<II", burstcmda, burstcmdb)
    header += struct.pack(">H", 0xAA11)
    header += struct.pack("<H", len(write_config))
    header += write_config
    header += struct.pack("<H", crc16_ccitt_false(bytes(header)))
    header += b"\xFF" * (header_size - len(header))
    return bytes(header)


def update_product_header(
    header: bytes,
    update_address: int,
    *,
    active_address: int | None = None,
) -> bytes:
    """Patch the update address of an existing product header.

    This mirrors the Huami updater, which reads
    ``NVMS_PRODUCT_HEADER_PART``, stores the received image offset at
    header+6, recomputes the CRC16 and writes both copies (0x0 and 0x1000).
    The flash configuration is preserved.
    """

    parsed = parse_product_header(header, 0)
    if parsed is None:
        raise ValueError("not a Pp product header")
    if not parsed.crc_ok:
        raise ValueError("product header CRC16 is invalid")
    active = parsed.active_address if active_address is None else active_address
    return build_product_header(
        active,
        update_address,
        burstcmda=parsed.burstcmda,
        burstcmdb=parsed.burstcmdb,
        write_config=parsed.config,
        header_size=len(header) if len(header) >= PRODUCT_HEADER_SIZE
        else PRODUCT_HEADER_SIZE,
    )


def parse_product_header(data: bytes, offset: int = 0) -> ProductHeader | None:
    if offset < 0 or offset + 22 > len(data):
        return None
    if data[offset : offset + 2] != PRODUCT_MAGIC:
        return None

    active, update, burst_a, burst_b = struct.unpack_from("<IIII", data, offset + 2)
    config_type = struct.unpack_from(">H", data, offset + 18)[0]
    config_len = struct.unpack_from("<H", data, offset + 20)[0]
    config_end = offset + 22 + config_len
    if config_type != 0xAA11 or config_end + 2 > len(data):
        return None

    config = data[offset + 22 : config_end]
    crc_stored = struct.unpack_from("<H", data, config_end)[0]
    crc_calc = crc16_ccitt_false(data[offset:config_end])
    return ProductHeader(
        offset=offset,
        active_address=active,
        update_address=update,
        burstcmda=burst_a,
        burstcmdb=burst_b,
        config_type=config_type,
        config_length=config_len,
        config=config,
        crc_stored=crc_stored,
        crc_calculated=crc_calc,
        crc_ok=crc_stored == crc_calc,
    )


def _parse_sections(data: bytes, start: int) -> tuple[list[ImageSection], int]:
    sections: list[ImageSection] = []
    pos = start
    while pos + 4 <= len(data) and len(sections) < 16:
        type_bytes = data[pos : pos + 2]
        # 0x0000 / 0xFFFF mark the end of the TLV list; anything that is not a
        # known section type is padding and must not be treated as a section.
        if type_bytes in (b"\x00\x00", b"\xFF\xFF") or type_bytes not in SECTION_NAMES:
            break
        length = struct.unpack_from("<H", data, pos + 2)[0]
        payload_start = pos + 4
        payload_end = payload_start + length
        if payload_end > len(data):
            break
        sections.append(
            ImageSection(
                offset=pos,
                type_bytes=type_bytes,
                name=SECTION_NAMES.get(type_bytes, type_bytes.hex()),
                length=length,
                payload=data[payload_start:payload_end],
            )
        )
        pos = payload_end
    return sections, pos


def parse_image_header(data: bytes, offset: int) -> ImageHeader | None:
    if offset < 0 or offset + 8 > len(data):
        return None

    if data[offset : offset + 2] == IMAGE_MAGIC:
        if offset + 34 > len(data):
            return None
        size = struct.unpack_from("<I", data, offset + 2)[0]
        crc_stored = struct.unpack_from("<I", data, offset + 6)[0]
        raw_version = data[offset + 10 : offset + 26]
        version = raw_version.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        timestamp = struct.unpack_from("<I", data, offset + 26)[0]
        ivt_offset = struct.unpack_from("<I", data, offset + 30)[0]
        sections, header_end = _parse_sections(data, offset + 34)
        header_len = header_end - offset
        payload_offset = offset + (ivt_offset if ivt_offset >= header_len else header_len)
        crc_calc = None
        crc_ok = None
        if size > 0 and payload_offset + size <= len(data):
            crc_calc = crc32(data[payload_offset : payload_offset + size])
            crc_ok = crc_calc == crc_stored
        return ImageHeader(
            offset=offset,
            size=size,
            crc_stored=crc_stored,
            crc_calculated=crc_calc,
            crc_ok=crc_ok,
            version=version,
            timestamp=timestamp,
            ivt_offset=ivt_offset,
            sections=sections,
            header_len=header_len,
            payload_offset=payload_offset,
        )

    if data[offset : offset + 4] == LEGACY_IMAGE_MAGIC:
        if offset + 0x40 > len(data):
            return None
        size = struct.unpack_from("<I", data, offset + 4)[0]
        crc_stored = struct.unpack_from("<I", data, offset + 8)[0]
        raw_version = data[offset + 12 : offset + 28]
        version = raw_version.split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        timestamp = struct.unpack_from("<I", data, offset + 28)[0]
        payload_offset = offset + 0x40
        crc_calc = None
        crc_ok = None
        if size > 0 and payload_offset + size <= len(data):
            crc_calc = crc32(data[payload_offset : payload_offset + size])
            crc_ok = crc_calc == crc_stored
        return ImageHeader(
            offset=offset,
            size=size,
            crc_stored=crc_stored,
            crc_calculated=crc_calc,
            crc_ok=crc_ok,
            version=version,
            timestamp=timestamp,
            ivt_offset=0x40,
            header_len=0x40,
            payload_offset=payload_offset,
        )

    return None


def _entropy(block: bytes) -> float:
    if not block:
        return 0.0
    counts = [0] * 256
    for byte in block:
        counts[byte] += 1
    total = len(block)
    result = 0.0
    for count in counts:
        if count:
            p = count / total
            result -= p * math.log2(p)
    return result


def analyze_flash(data: bytes, block_size: int = 0x10000) -> FlashAnalysis:
    analysis = FlashAnalysis(size=len(data))

    for offset in (0, PRODUCT_HEADER_SIZE):
        header = parse_product_header(data, offset)
        if header:
            analysis.product_headers.append(header)

    seen: set[int] = set()
    for product in analysis.product_headers:
        for address in (product.active_address, product.update_address):
            if address in seen or address >= len(data):
                continue
            seen.add(address)
            image = parse_image_header(data, address)
            if image:
                analysis.images.append(image)

    # Find additional image headers, but only accept plausible ones.
    for magic in (IMAGE_MAGIC, LEGACY_IMAGE_MAGIC):
        start = 0
        while len(analysis.images) < 32:
            pos = data.find(magic, start)
            if pos < 0:
                break
            start = pos + 1
            if pos in seen or pos % 4 != 0:
                continue
            image = parse_image_header(data, pos)
            if not image:
                continue
            if image.size <= 0 or image.size > len(data) - (image.payload_offset or pos):
                continue
            if image.crc_ok is False:
                continue
            seen.add(pos)
            analysis.images.append(image)

    for marker in HUAMI_MARKERS:
        hits: list[int] = []
        start = 0
        while len(hits) < 16:
            pos = data.find(marker, start)
            if pos < 0:
                break
            hits.append(pos)
            start = pos + 1
        if hits:
            analysis.marker_hits[marker.decode("ascii", "replace")] = hits

    for offset in range(0, len(data), block_size):
        block = data[offset : offset + block_size]
        if not block:
            break
        if block.count(block[:1]) == len(block) and block[0] in (0x00, 0xFF):
            analysis.erased_blocks.append(offset)
            continue
        if _entropy(block) > 7.5:
            analysis.high_entropy_blocks.append(offset)

    return analysis


def format_product(header: ProductHeader) -> str:
    return (
        f"product header @ 0x{header.offset:x}: "
        f"active=0x{header.active_address:x} update=0x{header.update_address:x} "
        f"config_len={header.config_length} crc={'ok' if header.crc_ok else 'BAD'}"
    )


def format_image(image: ImageHeader) -> str:
    crc = "unchecked" if image.crc_ok is None else ("ok" if image.crc_ok else "BAD")
    parts = [
        f"image @ 0x{image.offset:x}: size={image.size} version={image.version or '?'} "
        f"ivt=0x{image.ivt_offset:x} crc32={crc}"
    ]
    for section in image.sections:
        parts.append(f"  section {section.name} @ +0x{section.offset - image.offset:x} len={section.length}")
    return "\n".join(parts)


def format_analysis(analysis: FlashAnalysis) -> str:
    lines = [f"flash: {analysis.size} bytes ({analysis.size / (1024 * 1024):.1f} MiB)"]
    for product in analysis.product_headers:
        lines.append(format_product(product))
    for image in analysis.images:
        lines.append(format_image(image))
    if analysis.marker_hits:
        lines.append("markers:")
        for marker, hits in analysis.marker_hits.items():
            lines.append(f"  {marker}: " + ", ".join(f"0x{h:x}" for h in hits))
    if analysis.erased_blocks:
        lines.append(f"erased blocks: {len(analysis.erased_blocks)} (first 0x{analysis.erased_blocks[0]:x})")
    if analysis.high_entropy_blocks:
        lines.append(
            f"high-entropy blocks: {len(analysis.high_entropy_blocks)} "
            f"(first 0x{analysis.high_entropy_blocks[0]:x})"
        )
    return "\n".join(lines)

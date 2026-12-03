"""NVMS partition map recovered from the Mi Band 6 firmware.

The DA1469x SDK keeps a small table of ``{start_sector, size_sectors, id,
flags}`` entries (6 bytes each, 4 KB sectors).  The table is copied into a
linked list at boot by ``nvms_init`` and looked up by ``ad_nvms_open(id)``.

This module carries the table recovered from the official ``1.0.6.20``
payload at ``0x217ad8`` (14 entries).  It is a property of the shipped flash
layout, not of a dump, and it is what the updater uses to choose the inactive
firmware slot.  A different firmware version can in principle change the
unnamed partitions; the two firmware slots are the part to re-check first.
See ``docs/flash-layout.md`` for the evidence.

Nothing here writes to a device.
"""

from __future__ import annotations

from dataclasses import dataclass
import struct

SECTOR_SIZE = 0x1000
FLASH_SIZE = 32 * 1024 * 1024

#: Offset of the table inside the ``1.0.6.20`` payload (linked at 0).
NVMS_TABLE_OFFSET = 0x217AD8
NVMS_TABLE_COUNT = 14

#: Raw table bytes, little-endian ``<HHBB`` entries.
MB6_NVMS_TABLE = bytes.fromhex(
    "000002001300"
    "0200fe021100"
    "000300010a00"
    "0004fe021200"
    "fe0601000f01"
    "ff0601000500"
    "000700010c00"
    "00089a030900"
    "9a0b00080700"
    "9a13c1080800"
    "5b1c00010d00"
    "5b1d00010400"
    "5b1ea4010600"
    "ff1f01000200"
)

#: NVMS ids with a known role.
PRODUCT_HEADER_PART = 0x13
FIRMWARE_SLOT_A = 0x11
FIRMWARE_SLOT_B = 0x12

_PART_NAMES = {
    PRODUCT_HEADER_PART: "product header (two 4 KB copies at 0x0 and 0x1000)",
    FIRMWARE_SLOT_A: "firmware slot A",
    FIRMWARE_SLOT_B: "firmware slot B",
}


@dataclass(frozen=True)
class NvmsPartition:
    """One ``{start,size,id,flags}`` entry, in 4 KB sectors."""

    id: int
    start_sector: int
    size_sectors: int
    flags: int = 0

    @property
    def start(self) -> int:
        return self.start_sector * SECTOR_SIZE

    @property
    def size(self) -> int:
        return self.size_sectors * SECTOR_SIZE

    @property
    def end(self) -> int:
        return self.start + self.size

    @property
    def name(self) -> str:
        return _PART_NAMES.get(self.id, "")


def parse_nvms_table(data: bytes, count: int = NVMS_TABLE_COUNT) -> list[NvmsPartition]:
    """Parse ``count`` 6-byte NVMS entries.

    A zero size means "up to the next entry", matching the firmware's
    ``nvms_init``: it subtracts the next start from the current one.  The
    last entry must not use that form.
    """

    needed = count * 6
    if len(data) < needed:
        raise ValueError(f"need {needed} bytes for {count} entries, got {len(data)}")

    raw = []
    for index in range(count):
        start, size, part_id, flags = struct.unpack_from("<HHBB", data, index * 6)
        raw.append([start, size, part_id, flags])

    parts: list[NvmsPartition] = []
    for index, (start, size, part_id, flags) in enumerate(raw):
        if size == 0:
            if index + 1 >= len(raw):
                raise ValueError("last NVMS entry cannot infer its size")
            size = raw[index + 1][0] - start
            if size <= 0:
                raise ValueError(f"NVMS entry {index} has a non-positive size")
        parts.append(NvmsPartition(part_id, start, size, flags))
    return parts


MB6_PARTITIONS = parse_nvms_table(MB6_NVMS_TABLE)


def firmware_slots() -> tuple[NvmsPartition, NvmsPartition]:
    """Return the two application slots, A (low) and B (high)."""

    by_id = {part.id: part for part in MB6_PARTITIONS}
    return by_id[FIRMWARE_SLOT_A], by_id[FIRMWARE_SLOT_B]


def format_table(partitions: list[NvmsPartition] | None = None) -> str:
    parts = MB6_PARTITIONS if partitions is None else partitions

    lines = [
        "NVMS partitions (Mi Band 6 1.0.6.20, 4 KB sectors, 32 MB QSPI)",
        "",
        "  id    start       end         size        flags  role",
    ]
    for part in parts:
        role = part.name or "-"
        lines.append(
            f"  0x{part.id:02x}  0x{part.start:08x}  0x{part.end:08x}  "
            f"0x{part.size:08x}  0x{part.flags:02x}   {role}"
        )

    total = sum(part.size for part in parts)
    lines += [
        "",
        f"  {len(parts)} entries, {total} bytes covered "
        f"({total // (1024 * 1024)} MiB)",
        "",
        "The updater writes a new image to the slot that is not active, then",
        "stores that slot's offset in product-header field +6.  The official",
        "image is linked at 0; a base-0 build therefore boots from either slot.",
    ]
    return "\n".join(lines)

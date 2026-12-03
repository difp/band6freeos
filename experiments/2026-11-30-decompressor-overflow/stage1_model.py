#!/usr/bin/env python3
"""Model the proposed stage-1 rollback for a persistent BLE install.

This is a *logic* model, not a hardware emulator.  It answers one question:

    If `Pp.active` stays on the stock slot and `Pp.update` points at a
    custom slot, can a stage-1 boot manager recover from a custom image
    that crashes before it becomes healthy?

The model uses the real constraints from the band:

  * the ROM boots `Pp.update` when it differs from `Pp.active`;
  * the ROM does not write the product header (AN-B-093 §4.3.10);
  * the product header has two copies; a write is done backup-first, so a
    power loss during the write leaves at least one valid copy;
  * the custom slot is 0x2FE000 bytes; the last two sectors are free for a
    boot counter;
  * the counter is two sectors with sequence numbers and CRC-16/CCITT-FALSE,
    so an interrupted counter write falls back to the previous record;
  * if the attempt cannot be persisted, stage-1 rolls back to stock instead
    of jumping into a custom image that might crash forever.

Usage:
    python3 stage1_model.py

The C counterpart is `qspi_stage1.c` (+ `qspi_stage1_test.c`, 78 host
checks); this file remains the readable reference for the state machine.
"""

from __future__ import annotations

import struct

SECTOR = 0x1000
SLOT_SIZE = 0x2FE000
STOCK = 0x2000
CUSTOM = 0x400000
MAX_ATTEMPTS = 3

PP_MAGIC = b"Pp"
COUNTER_MAGIC = b"BC01"


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


class Flash:
    """A tiny NOR-flash model with power-loss injection."""

    def __init__(self) -> None:
        self.sectors: dict[int, bytes] = {}
        self.fail_sector: int | None = None
        self.fail_sectors: set[int] = set()

    def read(self, address: int, size: int) -> bytes:
        out = bytearray()
        while len(out) < size:
            base = address + len(out)
            sector = base & ~(SECTOR - 1)
            offset = base - sector
            data = self.sectors.get(sector, b"\xff" * SECTOR)
            take = min(SECTOR - offset, size - len(out))
            out += data[offset:offset + take]
        return bytes(out)

    def write(self, address: int, data: bytes) -> bool:
        sector = address & ~(SECTOR - 1)
        if sector == self.fail_sector or sector in self.fail_sectors:
            # A failed erase/program leaves the sector invalid, not half-new.
            self.sectors[sector] = b"\xff" * SECTOR
            if sector == self.fail_sector:
                self.fail_sector = None
            self.fail_sectors.discard(sector)
            return False
        offset = address - sector
        old = bytearray(self.sectors.get(sector, b"\xff" * SECTOR))
        old[offset:offset + len(data)] = data
        self.sectors[sector] = bytes(old)
        return True


class ProductHeader:
    """Two `Pp` copies; backup is written first, primary second."""

    def __init__(self, flash: Flash, active: int, update: int) -> None:
        self.flash = flash
        self.write(active, update)

    @staticmethod
    def _encode(active: int, update: int) -> bytes:
        body = PP_MAGIC + struct.pack("<II", active, update)
        body += struct.pack("<H", crc16(body))
        return body + b"\xff" * (SECTOR - len(body))

    @staticmethod
    def _decode(data: bytes) -> tuple[int, int] | None:
        if data[:2] != PP_MAGIC:
            return None
        active, update = struct.unpack_from("<II", data, 2)
        stored = struct.unpack_from("<H", data, 10)[0]
        if stored != crc16(data[:10]):
            return None
        return active, update

    def read(self) -> tuple[int, int]:
        primary = self._decode(self.flash.read(0, SECTOR))
        if primary is not None:
            return primary
        backup = self._decode(self.flash.read(SECTOR, SECTOR))
        if backup is not None:
            return backup
        raise RuntimeError("both product-header copies are invalid")

    def write(self, active: int, update: int, *, fail_primary: bool = False) -> bool:
        image = self._encode(active, update)
        if not self.flash.write(SECTOR, image):
            return False
        if fail_primary:
            self.flash.fail_sector = 0
        self.flash.write(0, image)
        # The backup is written first, so one valid copy is enough.  A failed
        # primary write is recovered by the ROM's backup fallback.
        return self.read() == (active, update)


class BootCounter:
    """Two-sector A/B counter at the tail of the custom slot."""

    def __init__(self, flash: Flash, slot_base: int) -> None:
        self.flash = flash
        self.sectors = (
            slot_base + SLOT_SIZE - SECTOR,
            slot_base + SLOT_SIZE - 2 * SECTOR,
        )

    @staticmethod
    def _encode(seq: int, count: int) -> bytes:
        body = COUNTER_MAGIC + struct.pack("<II", seq, count)
        body += struct.pack("<H", crc16(body))
        return body + b"\xff" * (SECTOR - len(body))

    @staticmethod
    def _decode(data: bytes) -> tuple[int, int] | None:
        if data[:4] != COUNTER_MAGIC:
            return None
        seq, count = struct.unpack_from("<II", data, 4)
        stored = struct.unpack_from("<H", data, 12)[0]
        if stored != crc16(data[:12]):
            return None
        return seq, count

    def _read_one(self, index: int) -> tuple[int, int] | None:
        return self._decode(self.flash.read(self.sectors[index], SECTOR))

    def load(self) -> tuple[int, int]:
        records = [self._read_one(0), self._read_one(1)]
        valid = [r for r in records if r is not None]
        if not valid:
            return 0, 0
        # Highest sequence wins.  A torn write is invalid and is ignored.
        return max(valid, key=lambda r: r[0])

    def _next_sector(self) -> int:
        records = [self._read_one(0), self._read_one(1)]
        if records[0] is None:
            return 0
        if records[1] is None:
            return 1
        return 0 if records[0][0] <= records[1][0] else 1

    def bump(self) -> int:
        seq, count = self.load()
        index = self._next_sector()
        new_seq, new_count = seq + 1, count + 1
        self.flash.write(self.sectors[index], self._encode(new_seq, new_count))
        if self._read_one(index) != (new_seq, new_count):
            return count  # torn write: previous record is still authoritative
        return new_count

    def reset(self) -> None:
        seq, _ = self.load()
        index = self._next_sector()
        self.flash.write(self.sectors[index], self._encode(seq + 1, 0))


class Band:
    def __init__(self) -> None:
        self.flash = Flash()
        self.pp = ProductHeader(self.flash, STOCK, STOCK)
        self.counter = BootCounter(self.flash, CUSTOM)
        self.history: list[str] = []

    def install(self) -> None:
        """The `0x82` shellcode: clear the counter and point update at the custom slot."""
        self.counter.reset()
        if not self.pp.write(STOCK, CUSTOM):
            raise RuntimeError("install: product-header write failed")
        self.history.clear()

    def stage1(self) -> str:
        _, count = self.counter.load()
        if count >= MAX_ATTEMPTS:
            active, update = self.pp.read()
            if not self.pp.write(active, active):
                # Keep retrying on the next boot; both copies cannot be lost
                # because the backup is written first.
                return "rollback-retry"
            return "rollback"
        # Fail safe: never jump to custom unless the attempt is durable.  A
        # torn counter write would otherwise let a crash loop forever.
        if self.counter.bump() != count + 1:
            active, _ = self.pp.read()
            if not self.pp.write(active, active):
                return "rollback-retry"
            return "rollback"
        return "jump"

    def os_boot(self, healthy: bool) -> str:
        if healthy:
            self.counter.reset()
            return "custom-healthy"
        return "custom-crash"

    def boot(self, healthy: bool) -> str:
        active, update = self.pp.read()
        if update == active:
            self.history.append("stock")
            return "stock"
        action = self.stage1()
        if action == "rollback":
            self.history.append("rollback")
            return "rollback"  # stage-1 resets; next boot is stock
        if action == "rollback-retry":
            self.history.append("rollback-retry")
            return "rollback-retry"  # reset; retry the Pp write
        result = self.os_boot(healthy)
        self.history.append(result)
        return result

    def power_cycles(self, healthy: bool, limit: int = 10) -> list[str]:
        for _ in range(limit):
            result = self.boot(healthy)
            if result == "stock":
                return self.history
        return self.history


def check(name: str, condition: bool) -> None:
    print(f"  {'PASS' if condition else 'FAIL'}: {name}")
    if not condition:
        raise AssertionError(name)


def main() -> int:
    print("stage-1 rollback model (logic only; not a hardware test)")

    print("\n1. healthy custom image")
    band = Band()
    band.install()
    check("install leaves active on stock", band.pp.read()[0] == STOCK)
    check("install points update at custom", band.pp.read()[1] == CUSTOM)
    history = band.power_cycles(healthy=True, limit=3)
    check("first boot reaches custom", history[0] == "custom-healthy")
    check("second boot stays custom", history[1] == "custom-healthy")
    check("active is still stock (no commit)", band.pp.read()[0] == STOCK)
    check("counter is cleared after healthy boot", band.counter.load()[1] == 0)

    print("\n2. custom image always crashes")
    band = Band()
    band.install()
    history = band.power_cycles(healthy=False, limit=10)
    check("first N boots are crashes", history[:MAX_ATTEMPTS] == ["custom-crash"] * MAX_ATTEMPTS)
    check("then stage-1 rolls back", history[MAX_ATTEMPTS] == "rollback")
    check("stock boots after rollback", history[MAX_ATTEMPTS + 1] == "stock")
    check("update now equals active", band.pp.read()[0] == band.pp.read()[1] == STOCK)

    print("\n3. power loss during a counter write")
    band = Band()
    band.install()
    band.boot(healthy=False)  # count 1
    band.flash.fail_sector = band.counter.sectors[band.counter._next_sector()]
    before = band.counter.load()[1]
    result = band.boot(healthy=False)  # torn write: must not jump to custom
    check("torn counter write keeps the old count", band.counter.load()[1] == before)
    check("torn counter write rolls back instead of jumping", result == "rollback")
    check("next boot is stock", band.boot(healthy=False) == "stock")

    print("\n3b. counter and rollback writes both fail")
    band = Band()
    band.install()
    band.boot(healthy=False)  # count 1
    band.flash.fail_sectors = {
        band.counter.sectors[band.counter._next_sector()],
        SECTOR,  # the backup Pp copy is written first
    }
    result = band.boot(healthy=False)
    check("no jump when the attempt cannot be persisted", result == "rollback-retry")
    check("primary header still names custom",
          band.pp.read() == (STOCK, CUSTOM))

    print("\n4. power loss during the rollback product-header write")
    band = Band()
    band.install()
    for _ in range(MAX_ATTEMPTS):
        band.boot(healthy=False)
    # The next stage-1 writes update=active; fail the primary copy.
    band.flash.fail_sector = 0
    check("rollback survives a failed primary write",
          band.boot(healthy=False) == "rollback")
    check("backup copy is valid and says stock", band.pp.read()[0] == STOCK)
    check("next boot is stock", band.boot(healthy=False) == "stock")

    print("\n5. retry after rollback")
    band = Band()
    band.install()
    band.power_cycles(healthy=False, limit=10)
    check("band is on stock before retry", band.pp.read()[0] == band.pp.read()[1] == STOCK)
    band.install()
    history = band.power_cycles(healthy=True, limit=3)
    check("retry reaches custom", history[0] == "custom-healthy")
    check("retry clears the counter", band.counter.load()[1] == 0)

    print("\nall stage-1 model checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Wake-gate test: re-send the benign pre-auth ``cmd 3`` repeatedly while the
owner keeps the band's screen awake.

Context: the ``0x0011`` app-channel dispatcher (``0x18b5e``) is gated by
``0x1a654`` = level of GPIO ``P0_25`` (AUDIT W16), which firmware toggles
while sequencing an external peripheral rail.  If that rail is the display,
waking the band should open the gate and ``0x86b8`` should answer
``83 19`` / ``83 24`` on the same characteristic.

``cmd 3`` is pre-auth and read-only; the payload is one byte ``03``.  When
the gate is closed the write is inert (only ``0xe08f4`` ack + gate test),
so repeating it is as harmless as a single one.
"""
from __future__ import annotations

import asyncio
import sys
import time

ROOT = "/home/ordin/Documents/Default Project/miband6-open"
sys.path.insert(0, f"{ROOT}/tools/src")

from miband6lab.ble.dfu_client import DfuClient  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
CHAR = "00000011-0000-3512-2118-0009af100700"

SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 75
PERIOD = 2.0


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


async def main() -> int:
    key = bytes.fromhex(open(f"{ROOT}/authkey.txt").read().strip())
    dfu = DfuClient(ADDR, key, auth_mode="new", timeout=40, bluez_path=PATH)
    notes: list[bytes] = []
    sent = 0

    def on_note(_c, data: bytes) -> None:
        notes.append(bytes(data))
        log(f"NOTIFY {bytes(data).hex()}")

    try:
        await dfu.connect()
        log("connected")
        await dfu.authenticate()
        log("authenticated")
        client = dfu.client
        await client.start_notify(CHAR, on_note)
        log("CCCD 0x5a subscribed; keep the band awake NOW")
        await asyncio.sleep(1.0)

        t0 = time.monotonic()
        while time.monotonic() - t0 < SECONDS:
            await client.write_gatt_char(CHAR, b"\x03", response=False)
            sent += 1
            log(f"cmd3 #{sent} written")
            await asyncio.sleep(PERIOD)

        await client.stop_notify(CHAR)
    finally:
        await dfu.disconnect()
    log(f"done: {sent} writes, {len(notes)} notifications "
        f"{[n.hex() for n in notes]}")
    return 0 if notes else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

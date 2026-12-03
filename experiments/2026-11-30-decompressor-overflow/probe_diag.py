#!/usr/bin/env python3
"""Diagnose why the cmd-3 probe produced no notification.

Reads the CCCD (0x5a) before/after subscribing and the characteristic value
before/after one approved cmd-3 write.  Only the single cmd 3 write changes
anything.
"""
from __future__ import annotations

import asyncio
import sys

sys.path.insert(0, "/home/ordin/Documents/Default Project/miband6-open/tools/src")

from bleak import BleakClient  # noqa: E402

from miband6lab.ble.dfu_client import ble_target  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
CHAR = "00000011-0000-3512-2118-0009af100700"
CCCD = 0x005A


def show(tag, value):
    if isinstance(value, (bytes, bytearray)):
        print(f"{tag}: {bytes(value).hex()}")
    else:
        print(f"{tag}: {value!r}")


async def try_read_desc(client):
    try:
        show("CCCD read", await client.read_gatt_descriptor(CCCD))
    except Exception as exc:  # noqa: BLE001
        print(f"CCCD read failed: {type(exc).__name__}: {exc}")


async def try_read_char(client):
    try:
        show("char read", await client.read_gatt_char(CHAR))
    except Exception as exc:  # noqa: BLE001
        print(f"char read failed: {type(exc).__name__}: {exc}")


async def main() -> int:
    notes = []

    def on_note(_c, data):
        notes.append(bytes(data))
        print(f"NOTIFY {bytes(data).hex()}")

    async with BleakClient(ble_target(ADDR, PATH), timeout=45) as client:
        print(f"connected mtu={getattr(client, 'mtu_size', None)}")
        await try_read_desc(client)
        await try_read_char(client)

        await client.start_notify(CHAR, on_note)
        print("subscribed")
        await asyncio.sleep(0.3)
        await try_read_desc(client)

        await client.write_gatt_char(CHAR, b"\x03", response=False)
        print("wrote 03")
        await asyncio.sleep(1.5)

        await try_read_char(client)
        await try_read_desc(client)
        await client.stop_notify(CHAR)

    print("notifications:", [n.hex() for n in notes])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

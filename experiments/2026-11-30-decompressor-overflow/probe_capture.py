#!/usr/bin/env python3
"""Capture run: one cmd 3 and one cmd 16 write, then wait for responses.

Run this while `sudo btmon -w /tmp/opencode/probe.btsnoop` is recording.
Both writes are short and bounded; no overflow, no flash.
"""
from __future__ import annotations

import asyncio
import sys

ROOT = "/home/ordin/Documents/Default Project/miband6-open"
sys.path.insert(0, f"{ROOT}/tools/src")

from miband6lab.ble.dfu_client import DfuClient  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
CHAR = "00000011-0000-3512-2118-0009af100700"


async def main() -> int:
    key = bytes.fromhex(open(f"{ROOT}/authkey.txt").read().strip())
    dfu = DfuClient(ADDR, key, auth_mode="new", timeout=40, bluez_path=PATH)
    notes = []
    try:
        await dfu.connect()
        await dfu.authenticate()
        print("authenticated")
        client = dfu.client
        await client.start_notify(CHAR, lambda _c, d: notes.append(bytes(d)))
        print("subscribed; waiting 1 s")
        await asyncio.sleep(1.0)

        await client.write_gatt_char(CHAR, b"\x03", response=False)
        print("wrote cmd3 03")
        await asyncio.sleep(2.0)

        await client.write_gatt_char(CHAR, bytes.fromhex("1041420200"),
                                     response=False)
        print("wrote cmd16 1041420200")
        await asyncio.sleep(3.0)

        await client.stop_notify(CHAR)
    finally:
        await dfu.disconnect()
    print("notifications:", [n.hex() for n in notes])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

#!/usr/bin/env python3
"""Live reachability probe for the app-protocol characteristic (AUDIT W14).

Sends one 1-byte pre-auth command (0x03) to characteristic
``00000011-0000-3512-2118-0009af100700`` (value handle 0x59) and waits for
the band's two-byte response notification.

Why this is safe:

* command 3 is in the pre-auth whitelist (commands 1-4, 11-12);
* with a 1-byte payload the handler copies 0 bytes, resets ``cur`` to 0 and
  takes its error path, which only sends ``83 19``;
* no overflow, no heap allocation, no scheduler state, no flash.

The response itself is the oracle: the band builds it from
``[ctx+0x58]`` (value handle) and ``[ctx+0x5a]`` (CCCD), so receiving
``83 xx`` proves the write reached ``0x86b8`` on handle 0x59.

Usage:
    python3 probe_app_char.py [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import sys

sys.path.insert(0, "/home/ordin/Documents/Default Project/miband6-open/tools/src")

from bleak import BleakClient  # noqa: E402

from miband6lab.ble.dfu_client import ble_target  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
APP_CHAR = "00000011-0000-3512-2118-0009af100700"
CMD = b"\x03"
WAIT_S = 5.0


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="connect and subscribe only, do not write")
    args = ap.parse_args()

    notes: list[bytes] = []

    def on_note(_char, data: bytearray) -> None:
        notes.append(bytes(data))
        print(f"NOTIFY {bytes(data).hex()}")

    async with BleakClient(ble_target(ADDR, PATH), timeout=45) as client:
        print(f"connected={client.is_connected} "
              f"mtu={getattr(client, 'mtu_size', None)}")

        await client.start_notify(APP_CHAR, on_note)
        print(f"subscribed to {APP_CHAR}")

        if args.dry_run:
            print("dry run: no write")
            await client.stop_notify(APP_CHAR)
            return 0

        print(f"write {CMD.hex()} (response=False)")
        await client.write_gatt_char(APP_CHAR, CMD, response=False)

        waited = 0.0
        while not notes and waited < WAIT_S:
            await asyncio.sleep(0.1)
            waited += 0.1

        await client.stop_notify(APP_CHAR)

    if notes and notes[0][:1] == b"\x83":
        print("PASS: value handle 0x59 reaches the app protocol (0x86b8)")
        return 0
    if notes:
        print(f"UNEXPECTED response: {[n.hex() for n in notes]}")
        return 2
    print("NO RESPONSE within %.1f s" % WAIT_S)
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

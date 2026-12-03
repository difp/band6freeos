#!/usr/bin/env python3
"""Authenticated reachability probe: one cmd 3 write to characteristic 0x0011.

Runs the normal Huami handshake (the same one the project already uses live,
on 0x0016/0x0017), then subscribes to the app characteristic and sends a
single 1-byte pre-auth command (0x03).  Waits for the band's ``83 xx``
notification.

No overflow, no heap, no scheduler state, no flash.  The command is in the
pre-auth whitelist, so it is valid even if the handler's own gate does not
see an encrypted link; the handshake is only here so attribute permissions
and the notify path are satisfied.
"""
from __future__ import annotations

import asyncio
import sys

ROOT = "/home/ordin/Documents/Default Project/miband6-open"
sys.path.insert(0, f"{ROOT}/tools/src")

from miband6lab.ble.dfu_client import DfuClient  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
APP_CHAR = "00000011-0000-3512-2118-0009af100700"
CCCD = 0x005A
WAIT_S = 6.0


async def main() -> int:
    key = bytes.fromhex(open(f"{ROOT}/authkey.txt").read().strip())
    notes: list[bytes] = []

    def on_note(_char, data) -> None:
        notes.append(bytes(data))
        print(f"NOTIFY {bytes(data).hex()}")

    dfu = DfuClient(ADDR, key, auth_mode="new", timeout=40,
                    bluez_path=PATH)
    try:
        await dfu.connect()
        print(f"connected mtu={dfu.mtu}")
        await dfu.authenticate()
        print("authenticated")

        client = dfu.client
        await client.start_notify(APP_CHAR, on_note)
        print(f"subscribed to {APP_CHAR}")
        try:
            print("CCCD:", bytes(await client.read_gatt_descriptor(CCCD)).hex())
        except Exception as exc:  # noqa: BLE001
            print(f"CCCD read failed: {type(exc).__name__}: {exc}")

        await client.write_gatt_char(APP_CHAR, b"\x03", response=False)
        print("wrote 03")

        waited = 0.0
        while not notes and waited < WAIT_S:
            await asyncio.sleep(0.1)
            waited += 0.1
        await client.stop_notify(APP_CHAR)
    finally:
        await dfu.disconnect()

    if notes and notes[0][:1] == b"\x83":
        print("PASS: value handle 0x59 reaches the app protocol (0x86b8)")
        return 0
    if notes:
        print(f"UNEXPECTED response: {[n.hex() for n in notes]}")
        return 2
    print(f"NO RESPONSE within {WAIT_S:.1f} s")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

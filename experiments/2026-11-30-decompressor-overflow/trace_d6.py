"""Trace every DFU notification around D6, with no frame filtering.

Stages a small container prefix, passes D5, sends D6, then records every
control frame with a timestamp and polls D1 periodically.  Unlike the other
scripts this does not use `_wait_for` for the trace, so stray/duplicate
frames are visible instead of being discarded.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, "/home/ordin/Documents/Default Project/miband6-open/tools/src")

from miband6lab import dfu  # noqa: E402
from miband6lab.ble.dfu_client import DfuClient, UUID_FIRMWARE_DATA  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
KEY = bytes.fromhex(
    Path("/home/ordin/Documents/Default Project/miband6-open/authkey.txt")
    .read_text().strip().removeprefix("0x"))

NAMES = {1: "0/idle", 2: "1/transferring", 3: "2/validating", 4: "3/validated",
         5: "4/finalizing", 6: "6/failed", 7: "7/failed2"}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="/tmp/opencode/res_prefix4.bin")
    ap.add_argument("--watch", type=float, default=60.0)
    args = ap.parse_args()

    data = Path(args.file).read_bytes()
    crc = dfu.firmware_crc32(data)
    events: list[tuple[float, str]] = []
    t0 = time.monotonic()

    def stamp() -> str:
        return f"{time.monotonic()-t0:7.2f}s"

    client = DfuClient(ADDR, KEY, mtu=23, timeout=30.0, auth_mode="new",
                       bluez_path=PATH)
    orig = client._on_control
    client._on_control = lambda c, d: (events.append(
        (time.monotonic(), bytes(d).hex())), orig(c, d))
    await client.connect()
    try:
        await client.authenticate()
        print(f"file={args.file} size={len(data)} crc=0x{crc:08x}", flush=True)

        await client._write_control(dfu.build_request_parameters())
        n = await client._wait_for(lambda x: x.command == dfu.CMD_REQUEST_PARAMETERS)
        print("D0", n.describe(), flush=True)
        await client._write_control(dfu.build_firmware_info(
            size=len(data), crc32_value=crc, chunk_size=0x2000, fw_type=0x82))
        n = await client._wait_for(lambda x: x.command == dfu.CMD_SEND_FIRMWARE_INFO)
        print("D2", n.describe(), flush=True)
        await client._write_control(dfu.build_start_transfer())
        n = await client._wait_for(lambda x: x.command == dfu.CMD_START_TRANSFER)
        print("D3", n.describe(), flush=True)
        pump = dfu.DataPump(data, 0x2000, 20)
        off = 0
        while off < len(data):
            block = pump.block(off)
            if block is None:
                break
            for pkt in block.packets:
                await client.client.write_gatt_char(
                    UUID_FIRMWARE_DATA, pkt, response=False)
                await asyncio.sleep(0.004)
            while True:
                n = await client._wait_for(
                    lambda x: x.is_progress or x.is_checksum_request)
                if n.is_checksum_request:
                    await client._write_control(dfu.build_checksum(data))
                    continue
                off = n.offset if n.offset is not None else block.end
                break
            print(f"data {off}/{len(data)}", flush=True)

        await client._write_control(dfu.build_complete_transfer())
        n = await client._wait_for(lambda x: x.command == dfu.CMD_COMPLETE_TRANSFER)
        print("D5", n.describe(), flush=True)

        await client._write_control(dfu.build_query_status())
        n = await client._wait_for(lambda x: x.command == dfu.CMD_QUERY_STATUS)
        b = n.raw[3] if len(n.raw) > 3 else None
        print(f"D1 raw={n.raw.hex()} state={NAMES.get(b)}", flush=True)

        mark = len(events)
        print("--- sending D6 ---", flush=True)
        t_d6 = time.monotonic()
        await client._write_control(dfu.build_finalize_update())

        next_poll = t_d6 + 2.0
        while time.monotonic() - t_d6 < args.watch:
            await asyncio.sleep(0.2)
            if time.monotonic() >= next_poll:
                next_poll += 10.0
                ev = len(events)
                try:
                    await client._write_control(dfu.build_query_status())
                    n = await client._wait_for(
                        lambda x: x.command == dfu.CMD_QUERY_STATUS, timeout=5.0)
                    bb = n.raw[3] if len(n.raw) > 3 else None
                    print(f"{stamp()} D1 raw={n.raw.hex()} "
                          f"state={NAMES.get(bb)}", flush=True)
                except Exception as exc:  # noqa: BLE001
                    print(f"{stamp()} D1 failed: {type(exc).__name__}", flush=True)
                print(f"{stamp()} ({ev - mark} new frames since D6)", flush=True)

        print("--- frames after D6 ---", flush=True)
        for when, raw in events[mark:]:
            print(f"  {when-t0:7.2f}s {raw}", flush=True)
        print(f"link connected: {getattr(client.client,'is_connected',None)}",
              flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"STOP {type(exc).__name__}: {exc}", flush=True)
    finally:
        await client.disconnect()


asyncio.run(main())

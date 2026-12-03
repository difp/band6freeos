"""One-shot live D6 runner for the shift-tolerant decompressor artifact.

Phases:
  1. D0/D2/D3 + full 421 401-byte upload into the inactive resource area.
  2. D5 with a long timeout (the band CRC-checks the whole partition).
  3. Only with --execute and only if D5 == 0x01: send D6 (one byte).

D6 runs the resource module's finish (0x545b8) -> 0x54d40 decompressor.  On
the hijack path the shellcode is entered from SRAM, copies the RAM image and
requests a reset; the 421 KB read has already overwritten the CMAC region, so
the BLE link dies during D6.  The only oracle is therefore the timeline:
when the link drops and when the band advertises/accepts a connection again.

No 0x05 reboot is sent.  Nothing is written unless the phases above run.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, "/home/ordin/Documents/Default Project/miband6-open/tools/src")

from miband6lab import dfu  # noqa: E402
from miband6lab.ble.dfu_client import DfuClient, UUID_FIRMWARE_DATA  # noqa: E402
from miband6lab.ble.preflight import read_preflight  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
KEY = bytes.fromhex(
    Path("/home/ordin/Documents/Default Project/miband6-open/authkey.txt")
    .read_text().strip().removeprefix("0x"))

STATE_NAMES = {1: "0/idle", 2: "1/transferring", 3: "2/validating",
               4: "3/validated", 5: "4", 6: "6/failed", 7: "7/failed"}


def make_client(timeout: float = 30.0) -> DfuClient:
    return DfuClient(ADDR, KEY, mtu=23, timeout=timeout, auth_mode="new",
                     bluez_path=PATH)


async def d1(client: DfuClient, timeout: float = 10.0) -> int | None:
    await client._write_control(dfu.build_query_status())
    try:
        note = await client._wait_for(
            lambda n: n.command == dfu.CMD_QUERY_STATUS, timeout=timeout)
    except (asyncio.TimeoutError, TimeoutError):
        print("   D1 timeout", flush=True)
        return None
    byte = note.raw[3] if len(note.raw) > 3 else None
    print(f"   D1 raw={note.raw.hex()} state={STATE_NAMES.get(byte, '?')}",
          flush=True)
    return byte


async def stage(client: DfuClient, data: bytes, fw_type: int,
                d5_timeout: float) -> bool:
    chunk = 0x2000
    packet = 20
    crc = dfu.firmware_crc32(data)

    await client._write_control(dfu.build_request_parameters())
    note = await client._wait_for(
        lambda n: n.command == dfu.CMD_REQUEST_PARAMETERS)
    print(f"D0 {note.describe()}", flush=True)
    if not note.success:
        return False
    chunk = note.chunk_size or chunk

    await client._write_control(dfu.build_firmware_info(
        size=len(data), crc32_value=crc, chunk_size=chunk, fw_type=fw_type))
    note = await client._wait_for(
        lambda n: n.command == dfu.CMD_SEND_FIRMWARE_INFO)
    print(f"D2 {note.describe()}", flush=True)
    if not note.success:
        return False

    await client._write_control(dfu.build_start_transfer())
    note = await client._wait_for(lambda n: n.command == dfu.CMD_START_TRANSFER)
    print(f"D3 {note.describe()}", flush=True)
    if not note.success:
        return False

    pump = dfu.DataPump(data, chunk, packet)
    offset = 0
    started = time.monotonic()
    last = started
    while offset < len(data):
        block = pump.block(offset)
        if block is None:
            break
        for pkt in block.packets:
            await client.client.write_gatt_char(
                UUID_FIRMWARE_DATA, pkt, response=False)
            await asyncio.sleep(0.004)
        while True:
            note = await client._wait_for(
                lambda n: n.is_progress or n.is_checksum_request, timeout=60.0)
            if note.is_checksum_request:
                await client._write_control(dfu.build_checksum(data))
                continue
            offset = note.offset if note.offset is not None else block.end
            break
        now = time.monotonic()
        if now - last >= 5.0:
            rate = offset / max(now - started, 1e-6)
            print(f"   {offset}/{len(data)} bytes ({100*offset/len(data):.1f}%), "
                  f"{rate/1024:.1f} KiB/s", flush=True)
            last = now
    print(f"   upload complete: {offset}/{len(data)} in "
          f"{time.monotonic()-started:.1f}s", flush=True)
    if offset != len(data):
        print("error: upload stopped early", flush=True)
        return False

    t = time.monotonic()
    await client._write_control(dfu.build_complete_transfer())
    try:
        note = await client._wait_for(
            lambda n: n.command == dfu.CMD_COMPLETE_TRANSFER,
            timeout=d5_timeout)
    except (asyncio.TimeoutError, TimeoutError):
        print(f"D5 TIMEOUT after {d5_timeout:.0f}s (no rejection seen)",
              flush=True)
        return False
    print(f"D5 {note.describe()} after {time.monotonic()-t:.1f}s", flush=True)
    return note.success


async def watch_d6(client: DfuClient, watch: float) -> tuple[str, float | None]:
    """Send D6 and report whether a reply arrived or the link dropped."""

    print("sending D6 (finalize / decompressor), no 0x05 reboot", flush=True)
    t0 = time.monotonic()
    try:
        await client._write_control(dfu.build_finalize_update())
    except Exception as exc:  # noqa: BLE001
        return f"write failed: {type(exc).__name__}: {exc}", time.monotonic() - t0

    loop = asyncio.get_running_loop()
    deadline = loop.time() + watch
    last = 0.0
    while loop.time() < deadline:
        connected = getattr(client.client, "is_connected", True)
        if not connected:
            return "link dropped", time.monotonic() - t0
        elapsed = time.monotonic() - t0
        if elapsed - last >= 30.0:
            print(f"   D6 running, {elapsed:.0f}s, link up", flush=True)
            last = elapsed
        remaining = max(0.2, min(deadline - loop.time(), 1.0))
        try:
            note = await client._wait_for(lambda n: True, timeout=remaining)
        except (asyncio.TimeoutError, TimeoutError):
            continue
        if note.command == dfu.CMD_FINALIZE_UPDATE:
            return f"D6 reply {note.describe()}", time.monotonic() - t0
        print(f"   note {note.describe()} raw={note.raw.hex()}", flush=True)
    return "no reply, link still up", time.monotonic() - t0


async def wait_reconnect(post: float) -> tuple[float | None, str | None, int | None]:
    """Poll for the band to come back; return (delay, firmware, battery)."""

    started = time.monotonic()
    while time.monotonic() - started < post:
        probe = make_client(timeout=8.0)
        try:
            await probe.connect()
        except Exception:  # noqa: BLE001
            await asyncio.sleep(2.0)
            continue
        delay = time.monotonic() - started
        firmware = battery = None
        try:
            report = await read_preflight(probe.client)
            firmware, battery = report.firmware, report.battery
        except Exception as exc:  # noqa: BLE001
            print(f"   preflight after reconnect failed: {exc}", flush=True)
        finally:
            try:
                await probe.disconnect()
            except Exception:  # noqa: BLE001
                pass
        return delay, firmware, battery
    return None, None, None


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="/tmp/opencode/stage-ram-any.bin")
    ap.add_argument("--expect-crc", default="0x7908ec10")
    ap.add_argument("--type", type=lambda s: int(s, 0), default=0x82)
    ap.add_argument("--d5-timeout", type=float, default=300.0)
    ap.add_argument("--execute", action="store_true",
                    help="send D6 after a successful D5 (live handoff)")
    ap.add_argument("--d6-watch", type=float, default=900.0)
    ap.add_argument("--post", type=float, default=120.0)
    args = ap.parse_args()

    data = Path(args.file).read_bytes()
    crc = zlib.crc32(data)
    print(f"file={args.file} size={len(data)} crc=0x{crc:08x} "
          f"type=0x{args.type:02x}", flush=True)
    if f"0x{crc:08x}" != args.expect_crc.lower():
        print(f"error: CRC 0x{crc:08x} != expected {args.expect_crc}; refusing",
              flush=True)
        return
    if args.type != dfu.FW_TYPE_RESOURCES_COMPRESSED:
        print("error: the D6 artifact must be sent as type 0x82", flush=True)
        return

    client = make_client()
    await client.connect()
    timeline: list[str] = []
    try:
        await client.authenticate()
        print("auth ok", flush=True)
        if not await stage(client, data, args.type, args.d5_timeout):
            print("RESULT: staging/validation failed; D6 NOT sent", flush=True)
            return
        await d1(client)
        if args.execute:
            byte = await d1(client)
            if byte != 4:
                print(f"refusing D6: D1 state is {byte!r}, not 3/validated "
                      "(byte 4)", flush=True)
                return
        if not args.execute:
            print("RESULT: staged and validated (D5=0x01); D6 NOT sent "
                  "(--execute not given)", flush=True)
            return

        print("---- D6 in 5 s; Ctrl-C aborts ----", flush=True)
        await asyncio.sleep(5.0)
        outcome, dt = await watch_d6(client, args.d6_watch)
        timeline.append(f"D6 -> {outcome} at +{dt:.1f}s")
        print(f"D6 outcome: {outcome} (+{dt:.1f}s)", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"STOP {type(exc).__name__}: {exc}", flush=True)
        timeline.append(f"stopped: {type(exc).__name__}: {exc}")
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    if args.execute:
        delay, firmware, battery = await wait_reconnect(args.post)
        if delay is None:
            timeline.append(f"band did not come back within {args.post:.0f}s")
        else:
            timeline.append(f"reconnected after {delay:.1f}s "
                            f"(firmware={firmware}, battery={battery}%)")
        print("\nTIMELINE")
        for line in timeline:
            print("  " + line)


asyncio.run(main())

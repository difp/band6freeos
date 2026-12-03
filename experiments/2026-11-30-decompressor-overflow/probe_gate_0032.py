"""Benign live probe: does a normal 2021 auth open the token gate for 0x0032?

What it does (only with --execute):
  1. connect to the band, MTU 23 (no MTU probe, no DFU)
  2. run the same ``--auth new`` ECDH handshake that already succeeds live
  3. send ONE type-3 request to endpoint ``0x0032`` with ``value = 0`` and a
     one-byte payload ``0x01`` (subcommand 1: build a 2-byte reply)
  4. print every notification on ``0x0017`` and disconnect

Why it is safe: subcommand 1 at ``0x4f548`` only serialises ``{02 01}`` and
queues a response.  It parses no payload, allocates no attacker-controlled
size and writes no global array.  No DFU command, no flash access, no reboot.

Expected if the gate is open: a response frame whose body is ``10 32 01 02
01`` (RESPONSE, cmd 0x32, status 1, data 02 01).  Silence means the token in
the frame ``value`` byte did not match any session slot.

Frame layout (2021 chunked): ``03 flags value seed seq [total u32 endpoint
u16] data``.  ``encode_frames`` puts ``value = 0`` in byte 2, the endpoint in
bytes 9-10 and the sequence in byte 4.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(
    0, "/home/ordin/Documents/Default Project/miband6-open/tools/src")

from miband6lab.ble import chunked  # noqa: E402
from miband6lab.ble.dfu_client import DfuClient  # noqa: E402

ADDR = "FF:F2:93:A3:A5:A3"
PATH = "/org/bluez/hci0/dev_FF_F2_93_A3_A5_A3"
KEY_FILE = Path("/home/ordin/Documents/Default Project/miband6-open/authkey.txt")
ENDPOINT = 0x0032
PAYLOAD = bytes([0x01])  # subcommand 1


def frames_for_probe() -> list[bytes]:
    return chunked.encode_frames(
        3, PAYLOAD, tag=(ENDPOINT & 0xFF, ENDPOINT >> 8), mtu=23)


async def run(wait: float) -> int:
    key = bytes.fromhex(KEY_FILE.read_text().strip().removeprefix("0x"))
    client = DfuClient(ADDR, key, mtu=23, timeout=30.0, auth_mode="new",
                       bluez_path=PATH)

    print(f"connect {ADDR}", flush=True)
    await client.connect()
    try:
        print("auth (new ECDH)", flush=True)
        await client.authenticate()
        print("auth OK", flush=True)

        # Drop the auth frames; keep only what the probe causes.
        client.frames.clear()

        frames = frames_for_probe()
        print("probe frames:", flush=True)
        for i, fr in enumerate(frames):
            print(f"  {i}: {fr.hex(' ')}", flush=True)

        for fr in frames:
            await client.client.write_gatt_char(
                chunked.UUID_CHUNKED_WRITE, fr, response=False)
            await asyncio.sleep(0.05)

        print(f"waiting {wait:.1f}s for notifications on 0x0017", flush=True)
        await asyncio.sleep(wait)

        notes = list(client.frames)
        print(f"notifications: {len(notes)}", flush=True)
        for raw in notes:
            print(f"  raw {raw.hex(' ')}", flush=True)
        for tag, body in chunked.decode_frames(notes):
            print(f"  msg tag={tag[0]:02x}{tag[1]:02x} body={body.hex(' ')}",
                  flush=True)
    finally:
        await client.disconnect()
        print("disconnected", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true",
                    help="actually connect and write the probe")
    ap.add_argument("--wait", type=float, default=6.0)
    args = ap.parse_args()

    print("probe: endpoint 0x0032, value 0, payload 01 (subcmd 1)")
    print("frames:", *[f.hex(" ") for f in frames_for_probe()])
    if not args.execute:
        print("dry run: pass --execute to run it on the band")
        return 0
    return asyncio.run(run(args.wait))


if __name__ == "__main__":
    raise SystemExit(main())

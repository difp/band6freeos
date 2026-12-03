#!/usr/bin/env python3
"""G2: write the read-only stage-1 image into slot A, 8 bytes per request.

The 2021 dispatcher hands the fake gate only the first 9-byte frame, so a
multi-frame request is useless.  ``bulk_shell`` keeps a cursor in SRAM and
accepts one 9-byte request at a time:

    M6B + offset u32 + pad(2)   arm; cursor = 0x2000 + offset (offset % 8 == 0)
    M6E + pad(6)                erase the 4 KiB sector at the cursor
    W   + 8 data bytes          program 8 bytes, advance the cursor
    M6D + addr u32 + len u16    alias read (verification)
    M6S + pad(6)                disarm and restore the real vtable

Stages, each with its own guard:

    plan     offline: verify the .fw container, print sectors/blocks
    selftest live, read-only: install bulk_shell, arm and re-read slot A
    backup   live, read-only: dump the region that G2 would overwrite
    write    live, flash write: erase + program + read back, per sector

The write stage never touches slot B, ``Pp`` or any address outside
0x2000..0xE190.  A sector that does not read back exactly is erased and
rewritten (up to three times); after that the run aborts with the band in a
partial but non-booting slot A (stock still boots from slot B).

Usage:
    python3 g2_write.py --stage plan
    python3 g2_write.py --stage selftest --execute --i-understand-ram-write --no-auth
    python3 g2_write.py --stage backup   --execute --i-understand-ram-write --no-auth
    python3 g2_write.py --stage write    --execute --i-understand-ram-write \
        --i-understand-flash-write --no-auth

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import pathlib
import struct
import sys
import zlib

import live_dump as ld
import g1_write as g1

HERE = pathlib.Path(__file__).parent
IMAGE = HERE.parent / "2026-12-02-stage1-image" / "stage1-readonly-failsafe.fw"
SLOT_A = 0x002000
IMG_SIZE = 49552
BLOCK = 8
SECTOR = 0x1000
END = SLOT_A + IMG_SIZE
VT_OFF = 0x280
U32 = struct.Struct("<I")
EXPECT_SHA = "d54617a496aeaed5a508a44b273b2862e455d4a0bab0ef3ae093e779adea925b"


def load_image() -> bytes:
    img = IMAGE.read_bytes()
    if len(img) != IMG_SIZE:
        raise SystemExit(f"image is {len(img)} bytes, expected {IMG_SIZE}")
    if img[:2] != b"Qq":
        raise SystemExit("image does not start with Qq")
    plen = U32.unpack_from(img, 2)[0]
    pcrc = U32.unpack_from(img, 6)[0]
    payload = img[0x400:0x400 + plen]
    if len(payload) != plen:
        raise SystemExit("Qq payload truncated")
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    if crc != pcrc:
        raise SystemExit(f"Qq payload CRC {crc:#x} != header {pcrc:#x}")
    sha = hashlib.sha256(img).hexdigest()
    if sha != EXPECT_SHA:
        raise SystemExit(f"image sha256 {sha} != expected {EXPECT_SHA}")
    return img


def sectors(img: bytes):
    """Yield (sector_addr, offset_in_image, slice) for every 4 KiB sector."""
    off = 0
    while off < len(img):
        yield SLOT_A + off, off, img[off:off + SECTOR]
        off += SECTOR


async def send_only(client, payload: bytes, mtu: int, seed: int = 0x61,
                    delay: float = 0.04) -> bool:
    ok = await ld.one_shot(client, payload, 0, seed, mtu)
    await asyncio.sleep(delay)
    return ok


async def read_flash(client, addr, length, mtu, rep, timeout=6.0):
    data = b""
    while len(data) < length:
        n = min(1016, length - len(data))
        chunk = await ld.read_chunk(client, addr + len(data), n, mtu,
                                    timeout, 3)
        if chunk is None or len(chunk) != n:
            rep.check(f"read {addr + len(data):#x}+{n}", False)
            return None
        data += chunk
    return data


async def install(client, shell, mtu, wait, rep):
    span = ld.build_span(shell, VT_OFF)
    payload = ld.cmd32_payload(ld.COUNT, span)
    print(f"install: shell={len(shell)} span={len(span)}", flush=True)
    if not await ld.one_shot(client, payload, 0, 0x21, mtu):
        rep.check("overflow link survived", False)
        return False
    await asyncio.sleep(wait)
    got = ld.messages(list(client.frames))
    if not any(body[:2] == b"\x08\x01" for _t, body in got):
        rep.check("overflow returned 08 01", False)
        return False
    data = await ld.read_chunk(client, 0, 16, mtu, 6.0, 2)
    rep.check("install probe read", data is not None)
    return data is not None


async def stage_selftest(client, mtu, args, rep):
    shell = (HERE / "bulk_shell.bin").read_bytes()
    if not await install(client, shell, mtu, args.wait, rep):
        return
    head = await read_flash(client, SLOT_A, 32, mtu, rep)
    if head is not None:
        rep.check("slot A head read", True, head[:8].hex())
        (HERE / "g2-slotA-head.bin").write_bytes(head)
    # M6B sends no reply; if the link survives and M6D still answers, the
    # no-reply return path is safe.
    ok = await send_only(client, b"M6B" + struct.pack("<I", 0) + bytes(2),
                         mtu, delay=0.2)
    rep.check("arm request sent", ok)
    again = await read_flash(client, SLOT_A, 32, mtu, rep)
    rep.check("link survived no-reply arm",
              again == head and head is not None)
    await send_only(client, b"M6S" + bytes(6), mtu, seed=0x71, delay=0.2)


def tagged(args, name: str) -> pathlib.Path:
    tag = f"-{args.tag}" if getattr(args, "tag", "") else ""
    return HERE / f"g2{tag}-{name}"


async def stage_backup(client, mtu, args, rep):
    shell = (HERE / "audit_shell.bin").read_bytes()
    if not await install(client, shell, mtu, args.wait, rep):
        return
    print(f"dump slot A 0x{SLOT_A:x}..0x{END:x} ({IMG_SIZE} bytes)", flush=True)
    data = await read_flash(client, SLOT_A, IMG_SIZE, mtu, rep)
    if data is None:
        rep.check("backup dump complete", False)
        return
    tagged(args, "slotA-before.bin").write_bytes(data)
    rep.check("backup dump complete", True,
              f"sha256={hashlib.sha256(data).hexdigest()[:16]}")
    tagged(args, "slotA-before.sha256").write_text(
        hashlib.sha256(data).hexdigest() + "\n")


async def stage_write(client, mtu, args, rep):
    if not tagged(args, "slotA-before.bin").exists():
        print("refusing: run --stage backup first (no backup on disk)")
        rep.check("backup present", False)
        return
    img = load_image()
    shell = (HERE / "bulk_shell.bin").read_bytes()
    if not await install(client, shell, mtu, args.wait, rep):
        return

    limit = args.max_sectors or 99
    for idx, (sector, off, chunk) in enumerate(sectors(img)):
        if idx >= limit:
            print(f"\nstopping after {limit} sector(s) (--max-sectors)",
                  flush=True)
            break
        want = chunk + b"\xff" * (SECTOR - len(chunk))
        print(f"\nsector {idx}: 0x{sector:06x} ({len(chunk)} bytes)",
              flush=True)
        ok = False
        last = ""
        for attempt in range(1, 4):
            delay = 0.04 if attempt == 1 else 0.10
            if not await send_only(client,
                                   b"M6B" + struct.pack("<I", off) + bytes(2),
                                   mtu, delay=0.2):
                last = "arm write failed"
                continue
            if not await send_only(client, b"M6E" + bytes(6), mtu,
                                   delay=0.3):
                last = "erase write failed"
                continue
            await asyncio.sleep(0.1)
            erased = await read_flash(client, sector, SECTOR, mtu, rep)
            if erased is None:
                return
            if erased != b"\xff" * SECTOR:
                last = "sector did not erase to FF"
                print(f"  try {attempt}: {last}", flush=True)
                continue

            sent = 0
            failed = False
            for b in range(0, len(chunk), BLOCK):
                block = chunk[b:b + BLOCK]
                if len(block) < BLOCK:
                    block += b"\xff" * (BLOCK - len(block))
                if not await send_only(client, b"W" + block, mtu,
                                       delay=delay):
                    last = f"write failed at block {b}"
                    failed = True
                    break
                sent += 1
            if failed or sent * BLOCK < len(chunk):
                print(f"  try {attempt}: {last}", flush=True)
                continue

            await asyncio.sleep(0.2)
            got = await read_flash(client, sector, SECTOR, mtu, rep)
            if got is None:
                return
            if got == want:
                ok = True
                break
            diff = sum(1 for a, b in zip(got, want) if a != b)
            last = f"{diff} differing byte(s)"
            print(f"  try {attempt}: {last}, retrying", flush=True)

        rep.check(f"sector 0x{sector:06x} written and verified", ok, last)
        if not ok:
            print(f"ABORT: sector 0x{sector:06x} failed three times", flush=True)
            return

    total = (len(img) + SECTOR - 1) // SECTOR
    n_written = min(min(limit, total) * SECTOR, IMG_SIZE)
    print(f"\nread back the first {n_written} written bytes", flush=True)
    got = await read_flash(client, SLOT_A, n_written, mtu, rep)
    if got is not None:
        label = ("full image matches the .fw file" if n_written == IMG_SIZE
                 else f"first {n_written} bytes match the .fw file")
        rep.check(label, got == img[:n_written],
                  f"sha256={hashlib.sha256(got).hexdigest()[:16]}")
        tagged(args, f"slotA-after-{n_written}.bin").write_bytes(got)


async def run(args, rep):
    key = bytes.fromhex(ld.KEY_FILE.read_text().strip().removeprefix("0x"))
    client = ld.DfuClient(ld.ADDR, key, mtu=args.mtu, timeout=30.0,
                          auth_mode="new", bluez_path=ld.PATH)
    print(f"connect {ld.ADDR}", flush=True)
    await client.connect()
    mtu = client.mtu
    print(f"mtu in use: {mtu}", flush=True)
    try:
        if args.no_auth:
            print("skip auth (persisted 0x0032 token)", flush=True)
        else:
            await client.authenticate()
            print("auth OK", flush=True)
        client.frames.clear()
        if args.stage == "selftest":
            await stage_selftest(client, mtu, args, rep)
        elif args.stage == "backup":
            await stage_backup(client, mtu, args, rep)
        elif args.stage == "write":
            await stage_write(client, mtu, args, rep)
    finally:
        if args.stage != "plan":
            await g1.restore(client, mtu, rep)
        await client.disconnect()
        print("disconnected", flush=True)
        rep.save(f"g2-{args.tag + '-' if args.tag else ''}{args.stage}-report")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=("plan", "selftest", "backup", "write"),
                    required=True)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--i-understand-ram-write", action="store_true")
    ap.add_argument("--i-understand-flash-write", action="store_true")
    ap.add_argument("--no-auth", action="store_true")
    ap.add_argument("--mtu", type=int, default=23)
    ap.add_argument("--wait", type=float, default=0.9)
    ap.add_argument("--max-sectors", type=int, default=0,
                    help="write only the first N sectors (0 = all)")
    ap.add_argument("--tag", default="",
                    help="suffix for artifacts/reports (e.g. b -> g2b-...)")
    args = ap.parse_args()

    img = load_image()
    if args.stage == "plan":
        print(f"image {IMAGE.name}: {len(img)} bytes, "
              f"sha256={hashlib.sha256(img).hexdigest()}")
        print(f"slot A window: 0x{SLOT_A:06x}..0x{END:06x}  "
              f"({len(list(sectors(img)))} sectors, "
              f"{(len(img) + BLOCK - 1) // BLOCK} blocks of {BLOCK})")
        for i, (sector, off, chunk) in enumerate(sectors(img)):
            print(f"  sector {i}: 0x{sector:06x} offset 0x{off:06x} "
                  f"{len(chunk)} bytes")
        return 0

    shell = "bulk_shell.bin" if args.stage in ("selftest", "write") \
        else "audit_shell.bin"
    if not (HERE / shell).exists():
        print(f"missing {shell}; run build_shells.sh")
        return 2
    if not args.execute:
        print(f"DRY RUN — G2 {args.stage} (nothing is sent)")
        if args.stage == "selftest":
            print("  1. install bulk_shell (RAM overflow only)")
            print("  2. read slot A head")
            print("  3. send M6B (no reply) and read again")
            print("  4. restore the real vtable")
        elif args.stage == "backup":
            print(f"  1. install audit_shell (RAM overflow only)")
            print(f"  2. dump 0x{SLOT_A:06x}..0x{END:06x} to "
                  f"{tagged(args, 'slotA-before.bin').name}")
            print("  3. restore the real vtable")
        else:
            print(f"  1. require {tagged(args, 'slotA-before.bin').name} "
                  "from --stage backup")
            print(f"  2. per sector: arm -> erase -> verify FF -> "
                  f"program 8-byte blocks -> read back")
            print("  3. retry a failing sector up to three times, then abort")
            print("  4. restore the real vtable")
            print(f"Flags: --execute --i-understand-ram-write "
                  f"--i-understand-flash-write")
        return 0
    if not args.i_understand_ram_write:
        print("refusing without --i-understand-ram-write")
        return 2
    if args.stage == "write" and not args.i_understand_flash_write:
        print("refusing flash write without --i-understand-flash-write")
        return 2
    rep = g1.Report()
    asyncio.run(run(args, rep))
    print(f"\n{'FAIL' if rep.failures else 'PASS'}: "
          f"{len(rep.failures)} problem(s)")
    return 1 if rep.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

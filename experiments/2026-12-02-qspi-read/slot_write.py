#!/usr/bin/env python3
"""Write an arbitrary stage-1 Qq image into the inactive slot A, per 8 bytes.

This is the G2 procedure generalised to a different image size: the proven
``bulk_shell`` source is assembled with ``--defsym IMG_SIZE=<len>`` so the
hard-coded write window ends exactly at the image, and the live writer uses
the same arm/erase/program/read-back protocol.

Safety properties (all inherited from G2/G2b):

* only addresses ``0x2000 .. 0x2000+len`` are erased or programmed;
* ``Pp`` (0x0..0x2000) and slot B (0x400000) are never written;
* ``Pp.active`` and ``Pp.update`` stay at the stock slot B, so the ROM
  keeps booting the stock image and the write is reversible;
* every sector is erased to FF, programmed and read back; a mismatch is
  retried three times, then the run aborts;
* the real vtable is restored on every exit path.

It does NOT write the OS at ``+0x20000``, the boot-counter sectors, or ``Pp``.
A slot written this way is not a complete bootable slot; that is deliberate.

Stages:
    plan      offline: validate the container and print sectors/blocks
    selftest  live, read-only: install the shell, arm, re-read slot A
    backup    live, read-only: dump the region this run can overwrite
    write     live flash write: erase + program + read-back, then verify

Usage:
    python3 slot_write.py --stage plan
    python3 slot_write.py --stage backup --execute --i-understand-ram-write \
        --no-auth
    python3 slot_write.py --stage write --execute --i-understand-ram-write \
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

import g1_write as g1
import g2_write as g2
import live_dump as ld

HERE = pathlib.Path(__file__).parent
DEFAULT_IMAGE = (HERE.parent / "2026-12-02-stage1-chainload"
                 / "stage1-boot.fw")
DEFAULT_SHA = "22691960bb79db87c16fc9ddd90ae270642fa60de392086b1198a05fe76e09a1"

SLOT_A = 0x002000
SECTOR = 0x1000
BLOCK = 8
STAGE1_WINDOW = 0x20000          # the stage-1 gets the first 128 KiB
U32 = struct.Struct("<I")
REF_DIR = pathlib.Path("/tmp/opencode")


def load_image(path: pathlib.Path, expect_sha: str) -> bytes:
    img = path.read_bytes()
    if len(img) < 0x400 + 8:
        raise SystemExit(f"{path}: too small")
    if img[:2] != b"Qq":
        raise SystemExit(f"{path}: not a Qq image")
    plen = U32.unpack_from(img, 2)[0]
    pcrc = U32.unpack_from(img, 6)[0]
    if len(img) != 0x400 + plen:
        raise SystemExit(f"{path}: {len(img)} bytes, header says "
                         f"{0x400 + plen}")
    payload = img[0x400:]
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    if crc != pcrc:
        raise SystemExit(f"{path}: payload CRC {crc:#x} != {pcrc:#x}")
    if len(img) % BLOCK:
        raise SystemExit(f"{path}: size is not a multiple of {BLOCK}")
    if len(img) > STAGE1_WINDOW:
        raise SystemExit(f"{path}: {len(img)} > 128 KiB stage-1 window")
    sha = hashlib.sha256(img).hexdigest()
    if expect_sha and sha != expect_sha:
        raise SystemExit(f"{path}: sha256 {sha} != expected {expect_sha}")
    return img


def sectors(img: bytes):
    off = 0
    while off < len(img):
        yield SLOT_A + off, off, img[off:off + SECTOR]
        off += SECTOR


def tagged(args, name: str) -> pathlib.Path:
    tag = f"-{args.tag}" if args.tag else ""
    return HERE / f"slot{tag}-{name}"


async def stage_selftest(client, mtu, args, img, rep):
    shell = (HERE / args.shell).read_bytes()
    if not await g2.install(client, shell, mtu, args.wait, rep):
        return
    head = await g2.read_flash(client, SLOT_A, 32, mtu, rep)
    if head is not None:
        rep.check("slot A head read", True, head[:8].hex())
        tagged(args, "slotA-head.bin").write_bytes(head)
    ok = await g2.send_only(client, b"M6B" + struct.pack("<I", 0) + bytes(2),
                            mtu, delay=0.2)
    rep.check("arm request sent", ok)
    again = await g2.read_flash(client, SLOT_A, 32, mtu, rep)
    rep.check("link survived no-reply arm",
              again == head and head is not None)


async def stage_backup(client, mtu, args, img, rep):
    shell = (HERE / "audit_shell.bin").read_bytes()
    if not await g2.install(client, shell, mtu, args.wait, rep):
        return
    print(f"dump slot A 0x{SLOT_A:x}..0x{SLOT_A + len(img):x} "
          f"({len(img)} bytes)", flush=True)
    data = await g2.read_flash(client, SLOT_A, len(img), mtu, rep)
    if data is None:
        rep.check("backup dump complete", False)
        return
    tagged(args, "slotA-before.bin").write_bytes(data)
    tagged(args, "slotA-before.sha256").write_text(
        hashlib.sha256(data).hexdigest() + "\n")
    rep.check("backup dump complete", True,
              f"sha256={hashlib.sha256(data).hexdigest()[:16]}")


async def post_flight(client, mtu, img, rep):
    """Prove Pp and the stock slot head are unchanged after the write."""
    data = await g2.read_flash(client, 0x0, 0x2000, mtu, rep)
    if data is None:
        rep.check("read Pp", False)
        return
    ref_path = REF_DIR / "product-header-0x0-0x2000.bin"
    if ref_path.exists():
        rep.check("Pp region matches reference",
                  data == ref_path.read_bytes())
    for off in (0x0, 0x1000):
        ph = ld.parse_product_header(data, off)
        ok = (ph is not None and ph.crc_ok
              and ph.active_address == 0x400000
              and ph.update_address == 0x400000
              and ph.burstcmda == 0xA82000EB
              and ph.burstcmdb == 0x66)
        rep.check(f"Pp @{off:#x} still points at stock B", ok,
                  f"crc={ph.crc_stored:#06x}" if ph else "missing")

    head = await g2.read_flash(client, 0x400000, 0x4000, mtu, rep)
    if head is None:
        rep.check("read slot B head", False)
        return
    ref_path = REF_DIR / "slotB-head.bin"
    if ref_path.exists():
        rep.check("slot B head matches reference",
                  head == ref_path.read_bytes())
    rep.check("slot B is still Qq", head[:2] == b"Qq")


async def stage_verify(client, mtu, args, img, rep):
    """Read the image back and re-check Pp/slot B; no flash write."""
    shell = (HERE / "audit_shell.bin").read_bytes()
    if not await g2.install(client, shell, mtu, args.wait, rep):
        return
    data = await g2.read_flash(client, SLOT_A, len(img), mtu, rep)
    if data is None:
        rep.check("read slot A image", False)
        return
    rep.check("slot A matches the .fw file", data == img,
              f"sha256={hashlib.sha256(data).hexdigest()[:16]}")
    await post_flight(client, mtu, img, rep)


async def stage_write(client, mtu, args, img, rep):
    backup = tagged(args, "slotA-before.bin")
    if not backup.exists():
        print("refusing: run --stage backup first (no backup on disk)")
        rep.check("backup present", False)
        return
    shell = (HERE / args.shell).read_bytes()
    if not await g2.install(client, shell, mtu, args.wait, rep):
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
            if not await g2.send_only(
                    client, b"M6B" + struct.pack("<I", off) + bytes(2),
                    mtu, delay=0.2):
                last = "arm write failed"
                continue
            if not await g2.send_only(client, b"M6E" + bytes(6), mtu,
                                      delay=0.3):
                last = "erase write failed"
                continue
            await asyncio.sleep(0.1)
            erased = await g2.read_flash(client, sector, SECTOR, mtu, rep)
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
                if not await g2.send_only(client, b"W" + block, mtu,
                                          delay=delay):
                    last = f"write failed at block {b}"
                    failed = True
                    break
                sent += 1
            if failed or sent * BLOCK < len(chunk):
                print(f"  try {attempt}: {last}", flush=True)
                continue

            await asyncio.sleep(0.2)
            got = await g2.read_flash(client, sector, SECTOR, mtu, rep)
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
            print(f"ABORT: sector 0x{sector:06x} failed three times",
                  flush=True)
            return

    total = (len(img) + SECTOR - 1) // SECTOR
    n_written = min(min(limit, total) * SECTOR, len(img))
    print(f"\nread back the first {n_written} written bytes", flush=True)
    got = await g2.read_flash(client, SLOT_A, n_written, mtu, rep)
    if got is not None:
        label = ("full image matches the .fw file" if n_written == len(img)
                 else f"first {n_written} bytes match the .fw file")
        rep.check(label, got == img[:n_written],
                  f"sha256={hashlib.sha256(got).hexdigest()[:16]}")
        tagged(args, f"slotA-after-{n_written}.bin").write_bytes(got)

    if n_written == len(img):
        await post_flight(client, mtu, img, rep)


async def run(args, rep):
    img = load_image(pathlib.Path(args.image), args.expected_sha)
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
            await stage_selftest(client, mtu, args, img, rep)
        elif args.stage == "backup":
            await stage_backup(client, mtu, args, img, rep)
        elif args.stage == "write":
            await stage_write(client, mtu, args, img, rep)
        elif args.stage == "verify":
            await stage_verify(client, mtu, args, img, rep)
    finally:
        await g1.restore(client, mtu, rep)
        await client.disconnect()
        print("disconnected", flush=True)
        rep.save(f"slot-{args.tag + '-' if args.tag else ''}"
                 f"{args.stage}-report")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage",
                    choices=("plan", "selftest", "backup", "write", "verify"),
                    required=True)
    ap.add_argument("--image", default=str(DEFAULT_IMAGE))
    ap.add_argument("--expected-sha", default=DEFAULT_SHA)
    ap.add_argument("--shell", default="bulk_shell_boot.bin",
                    choices=("bulk_shell.bin", "bulk_shell_boot.bin"))
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--i-understand-ram-write", action="store_true")
    ap.add_argument("--i-understand-flash-write", action="store_true")
    ap.add_argument("--no-auth", action="store_true")
    ap.add_argument("--mtu", type=int, default=23)
    ap.add_argument("--wait", type=float, default=0.9)
    ap.add_argument("--max-sectors", type=int, default=0,
                    help="write only the first N sectors (0 = all)")
    ap.add_argument("--tag", default="boot",
                    help="suffix for artifacts/reports")
    args = ap.parse_args()

    img = load_image(pathlib.Path(args.image), args.expected_sha)
    if args.stage == "plan":
        print(f"image {args.image}: {len(img)} bytes, "
              f"sha256={hashlib.sha256(img).hexdigest()}")
        print(f"slot A window: 0x{SLOT_A:06x}..0x{SLOT_A + len(img):06x}  "
              f"({len(list(sectors(img)))} sectors, "
              f"{(len(img) + BLOCK - 1) // BLOCK} blocks of {BLOCK})")
        for i, (sector, off, chunk) in enumerate(sectors(img)):
            print(f"  sector {i}: 0x{sector:06x} offset 0x{off:06x} "
                  f"{len(chunk)} bytes")
        return 0

    if not (HERE / args.shell).exists():
        print(f"missing {args.shell}; run build_shells.sh")
        return 2
    if not args.execute:
        print(f"DRY RUN — slot {args.stage} (nothing is sent)")
        if args.stage == "selftest":
            print("  1. install the shell (RAM overflow only)")
            print("  2. read slot A head")
            print("  3. send M6B (no reply) and read again")
            print("  4. restore the real vtable")
        elif args.stage == "backup":
            print(f"  1. install audit_shell (RAM overflow only)")
            print(f"  2. dump 0x{SLOT_A:06x}..0x{SLOT_A + len(img):06x} to "
                  f"{tagged(args, 'slotA-before.bin').name}")
            print("  3. restore the real vtable")
        elif args.stage == "verify":
            print("  1. install audit_shell (RAM overflow only)")
            print("  2. read slot A back and compare with the .fw file")
            print("  3. verify Pp and slot B are unchanged")
            print("  4. restore the real vtable")
        else:
            print(f"  1. require {tagged(args, 'slotA-before.bin').name} "
                  "from --stage backup")
            print(f"  2. per sector: arm -> erase -> verify FF -> "
                  f"program 8-byte blocks -> read back")
            print("  3. retry a failing sector up to three times, then abort")
            print("  4. verify Pp and slot B are unchanged")
            print("  5. restore the real vtable")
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

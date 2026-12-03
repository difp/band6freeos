#!/usr/bin/env python3
"""G0: safe read-only re-verification of the live band state.

Pure QSPI-alias reads through the *already proven* 2021 gate hook.  The only
RAM write is the same overflow span that installs the read shell; there is no
flash write, no product-header write, no manual mode, no JEDEC command, no
DFU, no reboot.  Every region is compared byte-for-byte against the reference
dump taken on 2026-12-02, and the stock image is checked by the device-side
CRC-32 so 2.3 MiB never crosses the link.

This is a *preparation* artifact.  It does nothing without --execute and
--i-understand-ram-write, and it must only be run after the owner approves G0.

Usage:
    python3 g0_read.py                       # dry run: print the plan
    python3 g0_read.py --execute --i-understand-ram-write --no-auth
    python3 g0_read.py --execute --i-understand-ram-write --no-auth --skip-tail

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import pathlib
import struct
import sys

import live_dump as ld

REF_DIR = pathlib.Path("/tmp/opencode")
HERE = pathlib.Path(__file__).parent
U32 = struct.Struct("<I")

EXPECTED_CRC32 = 0x60A76F66
IMAGE_SIZE = ld.IMAGE_SIZE
TAIL_BASE = 0x631644

# addr, length, reference file, sha256 of the reference
REGIONS = [
    (0x000000, 0x2000, "product-header-0x0-0x2000.bin",
     "31bcf87be0c5c1ca3a64f592ce8e5b14effe08997dd291c74b0de13c42d69480"),
    (0x002000, 0x4000, "slotA-head.bin",
     "47d8188aacdffb894c69b310d2ac0d1893017b5c8863424fc11b516b7523bde0"),
    (0x400000, 0x4000, "slotB-head.bin",
     "20f442e57016bb51beca2bfec407a5c121ed03f01e620a5b0933baedab2edfb1"),
]

# Small windows inside the slot-B tail, compared against the saved tail dump.
TAIL_ANCHORS = [0x0, 0x9BC, 0x9BC + 16, 838076 - 64]


class Report:
    def __init__(self):
        self.rows = []

    def check(self, what, ok, detail=""):
        self.rows.append({"what": what, "ok": bool(ok), "detail": detail})
        print(f"  {'PASS' if ok else 'FAIL'}: {what}"
              + (f"  [{detail}]" if detail else ""), flush=True)
        return ok

    @property
    def failures(self):
        return [r for r in self.rows if not r["ok"]]

    def save(self, path):
        path.write_text(json.dumps(self.rows, indent=2, ensure_ascii=False))
        lines = ["# G0 read-only verification", ""]
        for r in self.rows:
            lines.append(f"- {'PASS' if r['ok'] else 'FAIL'}: {r['what']}"
                         + (f" — {r['detail']}" if r['detail'] else ""))
        lines += ["", f"Result: {'FAIL' if self.failures else 'PASS'} "
                      f"({len(self.failures)} problem(s))"]
        path.with_suffix(".md").write_text("\n".join(lines) + "\n")


async def install_hook(client, mtu, args, rep):
    shell = (ld.HERE / "dump_shell.bin").read_bytes()
    span = ld.build_span(shell)
    p = ld.cmd32_payload(ld.COUNT, span)
    frames = ld.split_frames(p, 0, 0x21, mtu)
    print(f"install: payload={len(p)} frames={len(frames)}", flush=True)
    if not await ld.send_frames(client, frames):
        rep.check("overflow link survived", False)
        return False
    await asyncio.sleep(args.wait)
    got = ld.messages(list(client.frames))
    ok = any(body[:2] == b"\x08\x01" for _t, body in got)
    rep.check("overflow returned 08 01", ok)
    if not ok:
        return False
    data = await ld.read_chunk(client, 0x0, 16, mtu, args.timeout, args.retries)
    rep.check("install probe read 16 bytes", data is not None)
    return data is not None


async def restore_hook(client, mtu, args, rep):
    if not await ld.one_shot(client, ld.RESTORE, 0, 0x41, mtu):
        rep.check("restore request sent", False)
        return
    await asyncio.sleep(0.9)
    client.frames.clear()
    ok = False
    for value in dict.fromkeys((0, 0x41)):
        if not await ld.one_shot(client, b"\x01", value, 0x42, mtu):
            continue
        await asyncio.sleep(0.8)
        bodies = [b for _t, b in ld.messages(list(client.frames))]
        client.frames.clear()
        if any(b[:2] == b"\x02\x01" for b in bodies):
            ok = True
            break
    rep.check("real gate restored (02 01)", ok)


async def run(args):
    rep = Report()
    key = bytes.fromhex(ld.KEY_FILE.read_text().strip().removeprefix("0x"))
    client = ld.DfuClient(ld.ADDR, key, mtu=args.mtu, timeout=30.0,
                          auth_mode="new", bluez_path=ld.PATH)
    print(f"connect {ld.ADDR} (mtu={args.mtu or 'auto'})", flush=True)
    await client.connect()
    mtu = client.mtu
    print(f"mtu in use: {mtu}", flush=True)
    installed = False
    try:
        if args.no_auth:
            print("skip auth (persisted 0x0032 token)", flush=True)
        else:
            await client.authenticate()
            print("auth OK", flush=True)
        client.frames.clear()

        installed = await install_hook(client, mtu, args, rep)
        if not installed:
            print("ABORT: hook not installed", flush=True)
            return rep

        # 1. Product header, both copies.
        data = await ld.read_range(client, 0x0, 0x2000, None, ld.MAX_CHUNK,
                                   mtu, args.timeout, args.retries)
        if data is None:
            rep.check("read Pp region", False)
            return rep
        ref = (REF_DIR / REGIONS[0][2]).read_bytes()
        rep.check("Pp region matches reference", data == ref,
                  hashlib.sha256(data).hexdigest()[:16])
        for off in (0x0, 0x1000):
            ph = ld.parse_product_header(data, off)
            ok = (ph is not None and ph.crc_ok
                  and ph.active_address == 0x400000
                  and ph.update_address == 0x400000
                  and ph.burstcmda == 0xA82000EB
                  and ph.burstcmdb == 0x66)
            rep.check(f"Pp @{off:#x} fields + CRC16", ok,
                      f"crc={ph.crc_stored:#06x}" if ph else "missing")

        # 2. Slot A head (.res staging container, not a boot image).
        data = await ld.read_range(client, 0x2000, 0x4000, None, ld.MAX_CHUNK,
                                   mtu, args.timeout, args.retries)
        if data is None:
            rep.check("read slot A head", False)
        else:
            ref = (REF_DIR / REGIONS[1][2]).read_bytes()
            if data[:2] == b"Qq":
                known = [
                    (HERE.parent / "2026-12-02-stage1-image"
                     / "stage1-readonly-failsafe.fw", "read-only failsafe"),
                    (HERE.parent / "2026-12-02-stage1-chainload"
                     / "stage1-boot.fw", "chainloader stage-1"),
                ]
                rep.check("slot A holds a Qq image", True)
                for path, label in known:
                    img = path.read_bytes()
                    if len(img) >= len(data) and data == img[:len(data)]:
                        rep.check(f"slot A head == {label}", True)
                        break
                else:
                    rep.check("slot A head matches a known image", False,
                              data[:16].hex())
            elif data[9:15] == b"NERES;":
                rep.check("slot A is NERES; staging", True)
                rep.check("slot A head matches pre-G2 reference", data == ref)
            else:
                rep.check("slot A head recognised", False, data[:16].hex())

        # 3. Slot B head (stock Qq).
        data = await ld.read_range(client, 0x400000, 0x4000, None,
                                   ld.MAX_CHUNK, mtu, args.timeout,
                                   args.retries)
        if data is None:
            rep.check("read slot B head", False)
        else:
            ref = (REF_DIR / REGIONS[2][2]).read_bytes()
            rep.check("slot B head matches reference", data == ref)
            rep.check("slot B is Qq", data[:2] == b"Qq")

        # 4. Device-side CRC-32 of the whole stock image (no bulk transfer).
        client.frames.clear()
        if await ld.one_shot(client, ld.verify_request(0x400000), 0, 0x51, mtu):
            body = await ld.wait_for_body(
                client,
                lambda _t, b: len(b) >= 12 and b[:4] == b"M6C1"
                and U32.unpack_from(b, 4)[0] == 0x400000,
                args.timeout)
            if body is None:
                rep.check("device CRC-32 reply", False)
            else:
                got = U32.unpack_from(body, 8)[0]
                rep.check("stock image CRC-32 == 0x60A76F66",
                          got == EXPECTED_CRC32, f"{got:#010x}")
        else:
            rep.check("device CRC-32 request", False)

        # 5. Tail anchors (optional; the full tail was dumped on 2026-12-02).
        if not args.skip_tail:
            tail_ref = (REF_DIR / "slotB-tail.bin").read_bytes()
            res = (REF_DIR / "PANGU_L_59.res").read_bytes()
            for off in TAIL_ANCHORS:
                addr = TAIL_BASE + off
                n = 64
                data = await ld.read_chunk(client, addr, n, mtu,
                                           args.timeout, args.retries)
                if data is None:
                    rep.check(f"tail anchor {addr:#x}", False)
                    continue
                want = tail_ref[off:off + n]
                rep.check(f"tail anchor {addr:#x} matches", data == want)
            # The stale resource staging must equal the official .res slice.
            data = await ld.read_chunk(client, 0x632000, 64, mtu,
                                       args.timeout, args.retries)
            if data is not None:
                rep.check("tail staging == PANGU_L_59.res[0x232000:]",
                          data == res[0x232000:0x232040])
        return rep
    finally:
        if installed:
            await restore_hook(client, mtu, args, rep)
        await client.disconnect()
        print("disconnected", flush=True)
        rep.save(HERE / "g0-report.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--i-understand-ram-write", action="store_true")
    ap.add_argument("--no-auth", action="store_true")
    ap.add_argument("--mtu", type=int, default=23)
    ap.add_argument("--wait", type=float, default=0.9)
    ap.add_argument("--timeout", type=float, default=6.0)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--skip-tail", action="store_true")
    args = ap.parse_args()

    if not args.execute:
        print("DRY RUN — G0 safe read plan (nothing is sent):")
        print("  1. install the proven read shell (RAM overflow only)")
        print("  2. read 0x0..0x2000, compare + parse both Pp copies")
        print("  3. read slot A head 0x2000..0x6000: Qq image or NERES;")
        print("  4. read slot B head 0x400000..0x404000, compare, Qq")
        print("  5. device CRC-32 of stock image, expect 0x60A76F66")
        if not args.skip_tail:
            print("  6. tail anchors vs saved dump + PANGU_L_59.res slice")
        print("  7. restore the real vtable, probe 02 01")
        print("No flash write, no manual mode, no JEDEC, no DFU, no reboot.")
        print("Add --execute --i-understand-ram-write after owner approval.")
        return 0
    if not args.i_understand_ram_write:
        print("refusing without --i-understand-ram-write")
        return 2
    missing = [r[2] for r in REGIONS if not (REF_DIR / r[2]).exists()]
    if missing:
        print(f"missing reference dumps in {REF_DIR}: {missing}")
        return 2
    rep = asyncio.run(run(args))
    print(f"\n{'FAIL' if rep.failures else 'PASS'}: "
          f"{len(rep.failures)} problem(s)")
    return 1 if rep.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

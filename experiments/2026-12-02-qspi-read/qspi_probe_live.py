#!/usr/bin/env python3
"""G0b: live read-only QSPI fingerprint probe.

Installs ``qspi_probe_shell.bin`` through the proven overflow hook, sends
``M6P``, prints the JEDEC ID, SR1/SR2 and the CTRLMODE transitions,
then restores the real vtable and verifies it with the real gate.

The shell never sets WEL and never sends erase/program.  It only:
  * enters manual mode exactly like vendor 0x20000f70,
  * reads 0x9F, 0x05 and 0x35,
  * exits manual mode exactly like vendor 0x20001018.

The only possible bad outcome is a hang until reset.

Usage:
    python3 qspi_probe_live.py --execute --i-understand-ram-write \
        --i-understand-qspi-probe --no-auth

SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import struct
import sys

import live_dump as ld
import g1_write as g1

HERE = pathlib.Path(__file__).parent

KNOWN_32MIB = {
    (0xEF, 0x80, 0x19): "Winbond W25Q256JW (1.8 V)",
    (0xEF, 0x40, 0x19): "Winbond W25Q256JV/FV (3 V)",
    (0xC8, 0x40, 0x19): "GigaDevice GD25LQ256",
    (0x1C, 0x40, 0x19): "EON EN25Q256",
    (0x20, 0x40, 0x19): "Micron N25Q256",
}


async def collect(client, mtu: int, timeout: float, retries: int):
    for attempt in range(1, retries + 1):
        client.frames.clear()
        if not await ld.one_shot(client, b"M6P", 0, 0x51, mtu):
            print(f"  probe send failed (attempt {attempt})", flush=True)
            continue
        body = await ld.wait_for_body(
            client,
            lambda _t, b: b[:4] == b"M6P2" and len(b) == 24,
            timeout)
        if body is not None:
            return body
        got = ld.messages(list(client.frames))
        print(f"  no M6P2 reply (attempt {attempt}), {len(got)} messages",
              flush=True)
        for tag, b in got[:3]:
            print(f"    tag={tag[0]:02x}{tag[1]:02x} len={len(b)} "
                  f"head={b[:12].hex(' ')}", flush=True)
        await asyncio.sleep(0.3)
    return None


async def run(args) -> g1.Report:
    rep = g1.Report()
    shell = (HERE / "qspi_probe_shell.bin").read_bytes()
    key = bytes.fromhex(ld.KEY_FILE.read_text().strip().removeprefix("0x"))
    client = ld.DfuClient(ld.ADDR, key, mtu=args.mtu, timeout=30.0,
                          auth_mode="new", bluez_path=ld.PATH)
    installed = False
    probe = None
    print(f"connect {ld.ADDR} (mtu={args.mtu or 'auto'})", flush=True)
    await client.connect()
    mtu = client.mtu
    print(f"mtu in use: {mtu}", flush=True)
    try:
        if args.no_auth:
            print("skip auth (persisted session token)", flush=True)
        else:
            print("auth (new ECDH)", flush=True)
            await client.authenticate()

        span = ld.build_span(shell)
        payload = ld.cmd32_payload(ld.COUNT, span)
        print(f"install: shell={len(shell)} span={len(span)} "
              f"fake_vt={ld.BUF + ld.FAKE_VT_OFF:#x}", flush=True)
        installed = True
        if not await ld.one_shot(client, payload, 0, 0x21, mtu):
            rep.check("overflow link survived", False)
            return rep
        await asyncio.sleep(args.wait)
        got = ld.messages(list(client.frames))
        rep.check("overflow returned 08 01",
                  any(b[:2] == b"\x08\x01" for _t, b in got))

        body = await collect(client, mtu, args.timeout, args.retries)
        rep.check("M6P2 response received", body is not None)
        if body is None:
            return rep

        mfr, mem, cap = body[4], body[5], body[6]
        sr1, sr2, primask = body[7], body[8], body[9]
        mode_before, mode_in, mode_after = struct.unpack_from("<3I", body, 12)
        name = KNOWN_32MIB.get((mfr, mem, cap), "unknown")
        probe = {
            "jedec": [mfr, mem, cap],
            "jedec_hex": f"{mfr:02X} {mem:02X} {cap:02X}",
            "part": name,
            "sr1": sr1,
            "sr2": sr2,
            "primask": primask,
            "ctrlmode_before": mode_before,
            "ctrlmode_manual": mode_in,
            "ctrlmode_after": mode_after,
        }
        print(f"  JEDEC  {mfr:02X} {mem:02X} {cap:02X}  ({name})", flush=True)
        print(f"  SR1    {sr1:#04x}   SR2 {sr2:#04x}", flush=True)
        print(f"  CTRLMODE before {mode_before:#010x} -> manual "
              f"{mode_in:#010x} -> after {mode_after:#010x}", flush=True)

        rep.check("JEDEC is not erased/absent",
                  (mfr, mem, cap) != (0xFF, 0xFF, 0xFF) and
                  (mfr, mem, cap) != (0x00, 0x00, 0x00),
                  f"{mfr:02X} {mem:02X} {cap:02X}")
        rep.check("JEDEC capacity matches 32 MiB (0x19)",
                  cap == 0x19, f"{cap:#04x}")
        rep.check("JEDEC is a known 32 MiB part", name != "unknown", name)
        rep.check("SR1 is not busy", (sr1 & 0x01) == 0, f"{sr1:#04x}")
        rep.check("SR1 has no write enable", (sr1 & 0x02) == 0,
                  f"{sr1:#04x}")
        rep.check("SR2 reports quad enable (QE, bit 1)",
                  (sr2 & 0x02) != 0, f"{sr2:#04x}")
        rep.check("CTRLMODE before has AUTO", (mode_before & 0x01) != 0,
                  f"{mode_before:#x}")
        rep.check("manual mode cleared AUTO", (mode_in & 0x01) == 0,
                  f"{mode_in:#x}")
        rep.check("manual mode drives IO2/IO3 high (0x3C)",
                  (mode_in & 0x3C) == 0x3C, f"{mode_in:#x}")
        rep.check("CTRLMODE restored exactly", mode_after == mode_before,
                  f"{mode_after:#x} vs {mode_before:#x}")
        rep.check("PRIMASK was saved (0 or 1)", primask in (0, 1),
                  str(primask))
    finally:
        if installed:
            await g1.restore(client, mtu, rep)
        await client.disconnect()
        print("disconnected", flush=True)
        rep.save("qspi-probe-report")
        (HERE / "qspi-probe-raw.json").write_text(
            json.dumps(probe, indent=2) + "\n")
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--i-understand-ram-write", action="store_true")
    ap.add_argument("--i-understand-qspi-probe", action="store_true")
    ap.add_argument("--no-auth", action="store_true")
    ap.add_argument("--mtu", type=int, default=23)
    ap.add_argument("--timeout", type=float, default=6.0)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--wait", type=float, default=0.9)
    args = ap.parse_args()
    if not args.execute:
        print("DRY RUN — read-only probe: installs qspi_probe_shell, sends "
              "M6P, restores the vtable. No flash write, no Pp.")
        print("To run: --execute --i-understand-ram-write "
              "--i-understand-qspi-probe")
        return 0
    if not args.i_understand_ram_write:
        print("refusing: the overflow writes the proven SRAM span; add "
              "--i-understand-ram-write", file=sys.stderr)
        return 2
    if not args.i_understand_qspi_probe:
        print("refusing: manual QSPI mode stops XIP for a few microseconds; "
              "add --i-understand-qspi-probe", file=sys.stderr)
        return 2
    rep = asyncio.run(run(args))
    print(f"\n{'FAIL' if rep.failures else 'PASS'}: "
          f"{len(rep.failures)} problem(s)")
    return 1 if rep.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

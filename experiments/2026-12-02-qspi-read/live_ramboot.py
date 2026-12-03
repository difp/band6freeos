#!/usr/bin/env python3
"""Live RAM rehearsal of the MIT OS over the 2021-channel 0x0032 gate.

This is the safest possible "first light": the OS image is uploaded into
SRAM, started from SRAM, and never written to QSPI flash.  ``Pp``, both
boot slots, the boot counters and the CMAC image in flash are untouched, so
a fault or a hang returns the band to the stock firmware on the next reset
(the OS vector table requests SYSRESETREQ, and the stock watchdog is the
fallback).

Starting the OS (`boot`/`all`) is rate-limited by a fuse (see below); a
run of failed boots is what pushes the band onto its update screen.

Chain:
  1. install ``upload_shell.bin`` with the proven subcmd-7 overflow span;
  2. send ``M6B`` once, then one ``W`` + 8 bytes per BLE message (the 2021
     dispatcher hands the gate only the first 9-byte frame), into the
     window 0x20063800..0x20067000;
  3. install ``ram_shell.bin`` and read the window back, compare SHA-256;
     differing 8-byte blocks are re-armed and rewritten;
  4. install ``ramboot.bin`` (assembled with RAMBOOT_ADDR=0x20063800) and
     send one trigger frame.  The shell switches VTOR/MSP and starts the OS.

Nothing here writes flash.  Run stages separately to inspect the band
between them.  A dry ``plan`` run builds and checks all artifacts without
touching BLE.

The launch fuse keeps at most one `boot`/`all` per FUSE_WINDOW_S (6 h) in
``$XDG_STATE_HOME/miband6/ramboot-fuse.json`` (override the path with
``MIBAND6_RAMBOOT_FUSE``).  ``--force-fuse`` bypasses it deliberately;
install/upload/verify are not launches and are not limited.

Examples:
    python3 live_ramboot.py --stage plan
    python3 live_ramboot.py --stage plan --diag-cmi
    python3 live_ramboot.py --stage install --no-auth --execute \
        --i-understand-ram-write
    python3 live_ramboot.py --stage upload --no-auth --execute \
        --i-understand-ram-write
    python3 live_ramboot.py --stage verify --no-auth --execute
    python3 live_ramboot.py --stage boot --no-auth --execute \
        --i-understand-ram-write [--diag-cmi]
    python3 live_ramboot.py --stage all --no-auth --execute \
        --i-understand-ram-write [--diag-cmi]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import pathlib
import struct
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[1]
OS = ROOT / "experiments/2026-12-02-stage1-chainload"
STAGE1 = ROOT / "experiments/2026-11-30-decompressor-overflow"
NVMS = ROOT / "experiments/2026-12-03-nvms"
CMAC = ROOT / "experiments/2026-11-28-cmac"
WORK = pathlib.Path("/tmp/opencode/ramboot-artifacts")
TOOL = pathlib.Path("/home/ordin/zephyr-sdk-0.17.0/arm-zephyr-eabi/bin")

sys.path.insert(0, str(ROOT / "tools/src"))
sys.path.insert(0, str(HERE))

from miband6lab.ble.dfu_client import DfuClient  # noqa: E402
from live_dump import (ADDR, BUF, COUNT, FAKE_VT_OFF,  # noqa: E402
                       KEY_FILE, PATH, build_span, cmd32_payload, messages,
                       one_shot, send_frames, split_frames, wait_for_body)

RAM_IMAGE = 0x20063800
WINDOW_END = 0x20067000
BLOCK = 8
UPLOAD_SHELL = HERE / "upload_shell.S"
RAM_SHELL = HERE / "ram_shell.S"
RAMBOOT = OS / "ramboot.S"

# Safety fuse: the stock watchdog returns the band to the stock firmware
# ~27-39 s after a failed boot, and the bootloader counts those failed boots.
# A handful in a row puts the band on its "connect to app to update again"
# recovery screen, so a launch costs one slot and there is no way to buy
# another one quickly.  Only `boot`/`all` are launches; install/upload/verify
# are not.
FUSE_WINDOW_S = 6 * 3600
FUSE_MAX_LAUNCHES = 1
FUSE_ENV = "MIBAND6_RAMBOOT_FUSE"


def fuse_path() -> pathlib.Path:
    override = os.environ.get(FUSE_ENV)
    if override:
        return pathlib.Path(override)
    base = os.environ.get("XDG_STATE_HOME")
    root = pathlib.Path(base) if base else pathlib.Path.home() / ".local/state"
    return root / "miband6" / "ramboot-fuse.json"


def fuse_load() -> dict:
    try:
        data = json.loads(fuse_path().read_text())
    except (OSError, ValueError):
        return {"launches": []}
    if not isinstance(data, dict) or not isinstance(data.get("launches"), list):
        return {"launches": []}
    return data


def fuse_recent(state: dict, now: float | None = None) -> list[float]:
    now = time.time() if now is None else now
    return [t for t in state["launches"]
            if isinstance(t, (int, float)) and 0 <= now - t < FUSE_WINDOW_S]


def fuse_report(state: dict | None = None) -> None:
    state = fuse_load() if state is None else state
    recent = fuse_recent(state)
    print(f"fuse: {len(recent)} launch(es) in the last "
          f"{FUSE_WINDOW_S // 3600} h, limit {FUSE_MAX_LAUNCHES} "
          f"({fuse_path()})", flush=True)


def fuse_check(force: bool) -> bool:
    state = fuse_load()
    recent = fuse_recent(state)
    if not recent:
        return True
    if force:
        print(f"fuse: OVERRIDDEN, {len(recent)} launch(es) in the window; "
              f"only do this on a charged, healthy band", flush=True)
        return True
    next_at = min(recent) + FUSE_WINDOW_S
    wait = max(0.0, next_at - time.time())
    print(f"refusing: the RAM rehearsal already booted the OS "
          f"{len(recent)} time(s) in the last {FUSE_WINDOW_S // 3600} h.",
          flush=True)
    print(f"next launch in ~{wait / 60:.0f} min.  The fuse exists because a "
          f"run of failed boots puts the band on the update screen; use "
          f"--force-fuse only deliberately.", flush=True)
    return False


def fuse_record(image: bytes) -> None:
    state = fuse_load()
    launches = fuse_recent(state)
    launches.append(time.time())
    state["launches"] = launches
    state["last_image"] = hashlib.sha256(image).hexdigest()
    state["last_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    path = fuse_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n")


def tool(cmd: list[str]) -> None:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def build_artifacts(diag_cmi: bool = False, diag_h4: bool = False
                    ) -> tuple[bytes, bytes, bytes, bytes]:
    """Build the RAM-linked OS and the three shells; return raw bytes."""
    WORK.mkdir(parents=True, exist_ok=True)
    elf = WORK / "os_ram.elf"
    raw = WORK / "os_ram.bin"
    # The RAM rehearsal has a hard 14 KiB code window; size matters more
    # than speed there.
    opt = "-Os"
    extra = ["-DOS_DIAG_CMI"] if (diag_cmi or diag_h4) else []
    if diag_h4:
        extra += ["-DOS_DIAG_H4", "-DBLE_HCI_TX_H4"]
    tool([TOOL / "arm-zephyr-eabi-gcc", "-mcpu=cortex-m33", "-mthumb",
         "-nostdlib", "-ffreestanding", "-fno-builtin",
         # No IT blocks: Unicorn 2.1.4 mis-tracks ITSTATE after a 4-instruction
         # IT block and rejects the following B.W as invalid, so the offline
         # rehearsal cannot run a build that contains one.  Keeping the same
         # flags here means the image that is rehearsed is the image flown.
         "-fno-stack-protector", "-fno-if-conversion", "-fno-if-conversion2",
         opt, "-ffunction-sections",
         "-fdata-sections", "-Wl,--gc-sections",
         "-I", OS, "-I", STAGE1, "-I", CMAC, "-I", NVMS, "-I", HERE,
         "-DOS_RAM_BOOT", "-DOS_RAM_LINK", "-DOS_CMAC_FROM_FLASH",
         "-DOS_WARM_ATTACH", *extra,
         "-Wl,--build-id=none",
         "-T", OS / "os_skeleton_ram.ld", "-o", elf,
         OS / "os_startup.S", OS / "os_skeleton.c",
         OS / "os_libc.c", OS / "ble_hci.c", OS / "ble_gatts.c",
         OS / "ble_dfu.c",
         CMAC / "cmac_cmi.c", STAGE1 / "qspi_stage1.c",
         STAGE1 / "qspi_stage1_boot.c", CMAC / "cmac_boot.c",
         CMAC / "cmac_pdc.c",
         NVMS / "nvms_record.c"])
    tool([TOOL / "arm-zephyr-eabi-objcopy", "-O", "binary", elf, raw])
    image = raw.read_bytes()
    sp, reset = struct.unpack_from("<II", image, 0)
    if sp != 0x2007E000 or not (RAM_IMAGE <= (reset & ~1) < WINDOW_END):
        raise SystemExit(f"bad RAM OS vectors: sp={sp:#x} reset={reset:#x}")
    if len(image) > WINDOW_END - RAM_IMAGE:
        raise SystemExit(f"OS image does not fit the window: {len(image)}")

    bins = []
    for name, src, extra in (
            ("upload_shell", UPLOAD_SHELL, []),
            ("ram_shell", RAM_SHELL, []),
            ("ramboot", RAMBOOT,
             ["--defsym", f"RAMBOOT_ADDR={RAM_IMAGE:#x}"])):
        obj = WORK / f"{name}.o"
        out = WORK / f"{name}.bin"
        tool([TOOL / "arm-zephyr-eabi-as", "-mcpu=cortex-m33", "-mthumb",
             *extra, "-o", obj, src])
        tool([TOOL / "arm-zephyr-eabi-objcopy", "-O", "binary", "-j",
             ".text", obj, out])
        bins.append(out.read_bytes())
    upload, readback, ramboot = bins
    for name, blob in (("upload_shell", upload), ("ram_shell", readback),
                       ("ramboot", ramboot)):
        if not 0 < len(blob) <= FAKE_VT_OFF:
            raise SystemExit(f"{name} does not fit the fake vtable: "
                             f"{len(blob)} bytes")
    return image, upload, readback, ramboot


def show_plan(image: bytes, upload: bytes, readback: bytes,
              ramboot: bytes) -> None:
    sp, reset = struct.unpack_from("<II", image, 0)
    print(f"OS image: {len(image)} bytes, sp={sp:#x} reset={reset:#x}, "
          f"sha256={hashlib.sha256(image).hexdigest()}", flush=True)
    print(f"upload window: {RAM_IMAGE:#010x}..{WINDOW_END:#010x} "
          f"({WINDOW_END - RAM_IMAGE} bytes)", flush=True)
    print(f"blocks: {(len(image) + BLOCK - 1) // BLOCK} of {BLOCK} bytes",
          flush=True)
    print(f"upload_shell: {len(upload)} bytes -> {BUF:#x}", flush=True)
    print(f"readback shell: {len(readback)} bytes -> {BUF:#x}", flush=True)
    print(f"ramboot: {len(ramboot)} bytes -> VTOR {RAM_IMAGE:#x}", flush=True)
    print("flash writes: none; Pp and boot slots are never addressed",
          flush=True)


async def connect(args) -> tuple[DfuClient, int]:
    key = bytes.fromhex(KEY_FILE.read_text().strip().removeprefix("0x"))
    client = DfuClient(ADDR, key, mtu=args.mtu, timeout=30.0,
                       auth_mode="new", bluez_path=PATH)
    print(f"connect {ADDR} (mtu={args.mtu or 'auto'})", flush=True)
    await client.connect()
    mtu = client.mtu
    print(f"mtu in use: {mtu}", flush=True)
    if args.no_auth:
        print("skip auth (persisted 0x0032 token)", flush=True)
    else:
        print("auth (new ECDH)", flush=True)
        try:
            await client.authenticate()
            print("auth OK", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"auth failed: {exc}", flush=True)
            print("if the 2021 record is already burned, rerun with "
                  "--no-auth", flush=True)
            raise
    client.frames.clear()
    return client, mtu


async def install(client, shell: bytes, seed: int, wait: float) -> bool:
    span = build_span(shell)
    payload = cmd32_payload(COUNT, span)
    frames = split_frames(payload, 0, seed, client.mtu)
    print(f"install: payload={len(payload)} frames={len(frames)} "
          f"shell={len(shell)} fake_vt={BUF + FAKE_VT_OFF:#x}", flush=True)
    if not await send_frames(client, frames):
        print("  LINK LOST during the overflow", flush=True)
        return False
    await asyncio.sleep(wait)
    got = messages(list(client.frames))
    for tag, body in got:
        print(f"  overflow reply tag={tag[0]:02x}{tag[1]:02x} "
              f"body={body.hex(' ')}", flush=True)
    if not any(body[:2] == b"\x08\x01" for _tag, body in got):
        print("  no 08 01: the 0x0032 token is not set (auth first, then "
              "use --no-auth)", flush=True)
        return False
    # The overflow tail keeps the controller busy for a moment; an immediate
    # write can drop the link, so let the 2021 channel settle first.
    for _ in range(5):
        await asyncio.sleep(1.0)
        if not getattr(client.client, "is_connected", True):
            print("  link dropped after the overflow", flush=True)
            return False
    client.frames.clear()
    print("  link settled", flush=True)
    return True


async def command(client, payload: bytes, magic: bytes, addr: int,
                  wait: float, seed: int = 0x31) -> bytes | None:
    client.frames.clear()
    if not await one_shot(client, payload, 0, seed, client.mtu):
        return None

    def match(_tag, body):
        return (len(body) >= 12 and body[:4] == magic
                and struct.unpack_from("<I", body, 4)[0] == addr)

    return await wait_for_body(client, match, wait)


async def send_request(client, payload: bytes, wait: float,
                       seed: int = 0x31) -> bool:
    """Send one 9-byte gate request (single frame) and pace the link."""
    ok = getattr(client.client, "is_connected", True)
    print(f"  -> {payload[:3]!r} connected={ok}", flush=True)
    try:
        wrote = await one_shot(client, payload, 0, seed, client.mtu)
    except Exception as exc:  # noqa: BLE001
        print(f"  write raised {exc!r}, connected="
              f"{getattr(client.client, 'is_connected', None)}", flush=True)
        raise
    if not wrote:
        return False
    await asyncio.sleep(wait)
    return True


async def upload_blocks(client, image: bytes, offset: int, count: int,
                        wait: float, seed: int) -> bool:
    """Arm at `offset` and send `count` 8-byte blocks from the image."""
    if not await send_request(
            client, b"M6B" + struct.pack("<I", offset) + bytes(2),
            wait=0.2, seed=seed):
        return False
    for i in range(count):
        off = offset + i * BLOCK
        data = image[off:off + BLOCK]
        if len(data) < BLOCK:
            data += b"\xFF" * (BLOCK - len(data))
        if not await send_request(client, b"W" + data, wait, seed):
            return False
    return True


async def upload_image(client, image: bytes, wait: float) -> bool:
    n = (len(image) + BLOCK - 1) // BLOCK
    print(f"upload: arm 0, {n} blocks of {BLOCK} bytes", flush=True)
    if not await upload_blocks(client, image, 0, n, wait, 0x31):
        return False
    print(f"  {n}/{n} blocks sent", flush=True)
    return True


async def readback(client, length: int, wait: float, chunk: int = 1016
                   ) -> bytes | None:
    out = bytearray()
    while len(out) < length:
        addr = RAM_IMAGE + len(out)
        n = min(chunk, length - len(out))
        # The read gate and matcher need at least a 4-byte body; ask for
        # four bytes and keep the tail when the image ends unaligned.
        ask = n if n >= 4 else 4
        payload = b"M6R" + struct.pack("<IH", addr, ask)
        body = await command(client, payload, b"M6R1", addr, wait)
        if body is None or len(body) != 8 + ask:
            print(f"ABORT: readback {addr:#x}+{n} failed", flush=True)
            return None
        out += body[8:8 + n]
        print(f"  {len(out)}/{length} read", flush=True)
    return bytes(out)


async def verify_once(client, image, readback_shell, args, seed):
    if not await install(client, readback_shell, seed, args.wait):
        return None
    return await readback(client, len(image), args.wait)


async def verify_repair(client, image, upload, readback_shell, args):
    got = await verify_once(client, image, readback_shell, args, 0x22)
    for attempt in range(1, 3):
        if got is None:
            return None
        if got == image:
            return got
        bad = [off for off in range(0, len(image), BLOCK)
               if got[off:off + BLOCK] != image[off:off + BLOCK]]
        print(f"repair attempt {attempt}: {len(bad)} differing block(s)",
              flush=True)
        if not await install(client, upload, 0x21, args.wait):
            return None
        for off in bad:
            if not await upload_blocks(client, image, off, 1,
                                       args.delay, 0x31):
                return None
        got = await verify_once(client, image, readback_shell, args,
                                0x23 + attempt)
    return got


async def run(args) -> int:
    image, upload, readback_shell, ramboot = build_artifacts(
        args.diag_cmi or args.diag_h4, args.diag_h4)
    show_plan(image, upload, readback_shell, ramboot)
    if args.diag_h4:
        print("diagnostics: H:4 command TX + CMAC parser/queue snapshots "
              "(-Os)", flush=True)
    elif args.diag_cmi:
        print("diagnostics: OS_DIAG_CMI enabled (CMAC CMI state "
              "snapshots in the retained page)", flush=True)
    fuse_report()
    if args.stage == "plan":
        return 0
    if not args.execute:
        print("\nDRY RUN: add --execute --i-understand-ram-write",
              flush=True)
        return 0
    if not args.i_understand_ram_write:
        print("refusing: --execute needs --i-understand-ram-write",
              flush=True)
        return 1
    if args.stage in ("boot", "all") and not fuse_check(args.force_fuse):
        return 1

    client, _mtu = await connect(args)
    try:
        if args.stage in ("install", "upload", "all"):
            if not await install(client, upload, 0x21, args.wait):
                return 1
            if not await upload_image(client, image, args.delay):
                return 1
        if args.stage in ("verify", "all"):
            if args.stage == "verify":
                got = await verify_once(client, image, readback_shell,
                                        args, 0x21)
            else:
                got = await verify_repair(client, image, upload,
                                          readback_shell, args)
            if got is None:
                return 1
            same = got == image
            print(f"readback: {'MATCH' if same else 'MISMATCH'} "
                  f"sha256={hashlib.sha256(got).hexdigest()}", flush=True)
            if not same:
                return 1
        if args.stage == "restore":
            # The last installed shell owns the fake vtable; M6S restores it.
            if not await one_shot(client, b"M6S" + bytes(6), 0, 0x41,
                                  client.mtu):
                return 1
            await asyncio.sleep(0.9)
            print("restore replies:", flush=True)
            for tag, body in messages(list(client.frames)):
                print(f"  tag={tag[0]:02x}{tag[1]:02x} "
                      f"body={body.hex(' ')}", flush=True)
            client.frames.clear()
            ok = False
            for value in (0, 0x41):
                if not await one_shot(client, b"\x01", value, 0x42,
                                      client.mtu):
                    return 1
                await asyncio.sleep(0.8)
                bodies = [b for _t, b in messages(list(client.frames))]
                client.frames.clear()
                print(f"  probe value={value:#x}: "
                      f"{[b.hex(' ') for b in bodies]}", flush=True)
                if any(b[:2] == b"\x02\x01" for b in bodies):
                    ok = True
                    break
            print(f"real gate after restore: {'OPEN' if ok else 'SILENT'}",
                  flush=True)
            return 0 if ok else 1
        if args.stage in ("boot", "all"):
            if not await install(client, ramboot, 0x23, args.wait):
                return 1
            print("triggering: the link should drop and the OS advertise",
                  flush=True)
            fuse_record(image)
            client.frames.clear()
            t0 = time.monotonic()
            if not await one_shot(
                    client, b"M6B" + struct.pack("<I", 0) + bytes(2),
                    0, 0x31, client.mtu):
                print("trigger frame write failed", flush=True)
            dropped = False
            for _ in range(40):
                await asyncio.sleep(0.25)
                if not getattr(client.client, "is_connected", True):
                    dropped = True
                    print(f"link dropped {time.monotonic() - t0:.2f}s "
                          f"after the trigger", flush=True)
                    break
            if not dropped:
                print("link still up 10s after the trigger (ramboot did not "
                      "run?)", flush=True)
            print("trigger sent; scan for the OS advertisement", flush=True)
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", default="plan",
                    choices=("plan", "install", "upload", "verify", "boot",
                             "restore", "all"))
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--i-understand-ram-write", action="store_true")
    ap.add_argument("--no-auth", action="store_true")
    ap.add_argument("--mtu", type=int, default=23)
    ap.add_argument("--wait", type=float, default=1.0)
    ap.add_argument("--diag-cmi", action="store_true",
                    help="build with OS_DIAG_CMI: snapshot the CMAC's CMI "
                         "driver state into the retained page")
    ap.add_argument("--diag-h4", action="store_true",
                    help="build with OS_DIAG_H4: send plain H:4 commands "
                         "(Reset first), snapshot the CMAC RX parser and "
                         "message queue; implies --diag-cmi and -Os")
    ap.add_argument("--force-fuse", action="store_true",
                    help="ignore the launch fuse (only on a charged, "
                         "healthy band)")
    ap.add_argument("--delay", type=float, default=0.04,
                    help="pause between 8-byte block requests")
    args = ap.parse_args()
    if not 0.01 <= args.delay <= 0.5:
        ap.error("--delay must be 0.01..0.5")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())

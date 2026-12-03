from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import sys
from pathlib import Path

from . import __version__
from . import bootcheck
from . import dfu
from . import image as image_mod
from . import modules
from . import nvms
from .ble.preflight import format_report as format_preflight
from .ble.preflight import read_preflight
from .ble.auth import AuthError
from .ble.dfu_client import DfuError
from .ble.dfu_client import ble_target
from .da1469x import (
    FLASH_PROFILES,
    analyze_flash,
    build_product_header,
    format_analysis,
    parse_image_header,
    parse_product_header,
    update_product_header,
)
from .fw import format_report as format_fw_report
from .fw import parse_fw
from .huami import describe, format_human
from .otp import format_report, parse_otp


def _to_jsonable(value):
    if dataclasses.is_dataclass(value):
        return {k: _to_jsonable(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(v) for v in value]
    if isinstance(value, bytes):
        return value.hex()
    if hasattr(value, "value"):  # Enum
        return value.value
    return value


def _read(path: str) -> bytes:
    return Path(path).read_bytes()


def cmd_huami(args: argparse.Namespace) -> int:
    data = _read(args.file)
    image = describe(data)
    if args.json:
        print(json.dumps(_to_jsonable(image), indent=2))
    else:
        print(format_human(image))
    return 0


def cmd_flash(args: argparse.Namespace) -> int:
    data = _read(args.file)
    analysis = analyze_flash(data)
    if args.json:
        print(json.dumps(_to_jsonable(analysis), indent=2))
    else:
        print(format_analysis(analysis))
    return 0


def cmd_fw(args: argparse.Namespace) -> int:
    data = _read(args.file)
    report = parse_fw(data)
    if args.json:
        print(json.dumps(_to_jsonable(report), indent=2))
    else:
        print(format_fw_report(report))
    return 0


def cmd_otp(args: argparse.Namespace) -> int:
    data = _read(args.file)
    report = parse_otp(data)
    if args.json:
        print(json.dumps(_to_jsonable(report), indent=2))
    else:
        print(format_report(report))
    return 0


def cmd_nvms(args: argparse.Namespace) -> int:
    partitions = nvms.MB6_PARTITIONS
    if args.json:
        payload = {
            "sector_size": nvms.SECTOR_SIZE,
            "flash_size": nvms.FLASH_SIZE,
            "table_offset": nvms.NVMS_TABLE_OFFSET,
            "partitions": [
                {
                    "id": part.id,
                    "start": part.start,
                    "end": part.end,
                    "size": part.size,
                    "flags": part.flags,
                    "name": part.name,
                }
                for part in partitions
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(nvms.format_table(partitions))
    return 0


def _parse_int(value: str) -> int:
    return int(value, 0)


def cmd_dfu_build(args: argparse.Namespace) -> int:
    payload = _read(args.payload)
    built = image_mod.build_image(
        payload,
        version=args.version,
        timestamp=args.timestamp,
        ivt_offset=args.ivt,
    )
    Path(args.output).write_bytes(built.data)
    print(
        f"wrote {args.output}: {len(built.data)} bytes, "
        f"payload {built.payload_size}, crc32 0x{built.crc32_value:08x}, "
        f"version {built.version}"
    )
    return 0


def cmd_dfu_patch(args: argparse.Namespace) -> int:
    data = _read(args.input)
    patched = image_mod.patch_version(data, args.version)
    Path(args.output).write_bytes(patched)
    issues = image_mod.validate(patched)
    print(f"wrote {args.output}: {len(patched)} bytes, version {args.version}")
    if issues:
        for issue in issues:
            print(f"error: {issue}", file=sys.stderr)
        return 1
    print("payload CRC32 repaired")
    print(
        "warning: HMFWSIGN signature is now invalid; the band rejects this image "
        "at D5 (status 0x43), and there is no upgrade-without-validate path"
    )
    return 0


def cmd_dfu_inspect(args: argparse.Namespace) -> int:
    data = _read(args.file)
    report = parse_fw(data)
    print(format_fw_report(report))
    print()
    parsed = parse_image_header(data, 0)
    if parsed is not None:
        print(
            f"image: payload 0x{parsed.payload_offset or 0:x}+{parsed.size}, "
            f"ivt 0x{parsed.ivt_offset:x}, crc32 "
            f"{'ok' if parsed.crc_ok else 'BAD' if parsed.crc_ok is False else 'unchecked'}"
        )
    issues = image_mod.validate(data)
    if issues:
        for issue in issues:
            print(f"issue: {issue}")
    else:
        print("structure: ok")
    updater_issues = dfu.check_updater_limits(data)
    if updater_issues:
        for issue in updater_issues:
            print(f"issue: {issue}")
    else:
        print("updater limits: ok")
    print(f"dfu: {dfu.summary(len(data), dfu.firmware_crc32(data), 0, dfu.FW_TYPE_FIRMWARE)}")
    return 0 if not issues and not updater_issues else 1


def cmd_dfu_check_boot(args: argparse.Namespace) -> int:
    data = _read(args.file)
    report = bootcheck.check_boot(data, slot_size=args.slot_size)
    if args.json:
        print(json.dumps(_to_jsonable(report), indent=2))
    else:
        print(bootcheck.format_report(report))
    return 0 if report.ok else 1


def cmd_dfu_audit_modules(args: argparse.Namespace) -> int:
    data = _read(args.file)
    kwargs = {}
    if args.registry is not None:
        kwargs["registry"] = args.registry
    if args.ecdsa is not None:
        kwargs["ecdsa_verifier"] = args.ecdsa
    if args.writer is not None:
        kwargs["product_header_writer"] = args.writer
    report = modules.audit(data, **kwargs)
    if args.json:
        print(json.dumps(_to_jsonable(report), indent=2))
    else:
        print(modules.format_report(report))
    return 0 if report.ok else 1


def _hex_bytes(value: str) -> bytes:
    text = value.replace(" ", "").replace("0x", "").replace(",", "")
    try:
        return bytes.fromhex(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"invalid hex bytes: {value!r}") from exc


def cmd_dfu_product_header(args: argparse.Namespace) -> int:
    if args.from_file:
        if args.update is None:
            print("error: --update is required with --from", file=sys.stderr)
            return 2
        header = update_product_header(
            _read(args.from_file), args.update,
            active_address=args.active,
        )
        source = f"patched from {args.from_file}"
    else:
        if args.active is None:
            print("error: --active is required", file=sys.stderr)
            return 2
        update = args.active if args.update is None else args.update
        header = build_product_header(
            args.active,
            update,
            flash=args.flash,
            burstcmda=args.burstcmda,
            burstcmdb=args.burstcmdb,
            write_config=args.config,
        )
        source = f"new header ({args.flash})"
    Path(args.output).write_bytes(header)

    parsed = parse_product_header(header, 0)
    if parsed is None or not parsed.crc_ok:
        print("error: generated header does not parse", file=sys.stderr)
        return 1

    print(f"wrote {args.output}: {len(header)} bytes, {source}")
    print(f"  active: 0x{parsed.active_address:08x}")
    print(f"  update: 0x{parsed.update_address:08x}")
    print(f"  burst:  0x{parsed.burstcmda:08x} / 0x{parsed.burstcmdb:08x}")
    print(f"  config: {parsed.config.hex(' ') or '(empty)'}")
    print(f"  crc16:  0x{parsed.crc_stored:04x} (ok)")
    print()
    print("write the same 4096 bytes at flash offset 0x0 and 0x1000")
    print("backup; this header is not part of a Huami .fw update")
    return 0


def _firmware_type(value: str) -> int:
    names = {
        "firmware": dfu.FW_TYPE_FIRMWARE,
        "font": dfu.FW_TYPE_FONT,
        "resources": dfu.FW_TYPE_RESOURCES,
        "gps": dfu.FW_TYPE_GPS,
        "watchface": dfu.FW_TYPE_WATCHFACE,
        "app": dfu.FW_TYPE_APP,
        "font-latin": dfu.FW_TYPE_FONT_LATIN,
        "changelog": dfu.FW_TYPE_CHANGELOG,
        "resources-compressed": dfu.FW_TYPE_RESOURCES_COMPRESSED,
    }
    if value in names:
        return names[value]
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"unknown firmware type: {value}") from exc


def _bleak_error() -> str:
    return (
        "bleak is not installed. From tools/, run `pip install -e '.[ble]'` "
        "(in a venv), or `pip install bleak`, or point PYTHONPATH at a "
        "directory that contains it."
    )


def cmd_dfu_scan(args: argparse.Namespace) -> int:
    async def run() -> list:
        try:
            from bleak import BleakScanner
        except ImportError as exc:
            raise SystemExit(_bleak_error()) from exc

        return await BleakScanner.discover(timeout=args.timeout)

    devices = asyncio.run(run())
    needle = args.match.lower()
    for device in devices:
        name = device.name or ""
        if args.all or needle in name.lower():
            rssi = getattr(device, "rssi", None)
            suffix = f"  rssi={rssi}" if rssi is not None else ""
            print(f"{device.address}  {name}{suffix}")
    return 0


def cmd_dfu_preflight(args: argparse.Namespace) -> int:
    async def run():
        try:
            from bleak import BleakClient
        except ImportError as exc:
            raise SystemExit(_bleak_error()) from exc

        async with BleakClient(
                ble_target(args.address, getattr(args, "bluez_path", None)),
                timeout=args.timeout) as client:
            return await read_preflight(client, mtu=args.mtu or None)

    try:
        report = asyncio.run(run())
    except Exception as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(f"address: {args.address}")
    print(format_preflight(report))
    return 0 if report.ready else 1


def _load_pairing_key(args: argparse.Namespace) -> bytes:
    if getattr(args, "key_hex", None):
        text = args.key_hex
    elif getattr(args, "key_file", None):
        text = Path(args.key_file).read_text(encoding="ascii")
    else:
        raise ValueError("--key-hex or --key-file is required")
    text = text.strip()
    if text[:2].lower() == "0x":
        text = text[2:]
    try:
        key = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("pairing key must be 32 hex characters") from exc
    if len(key) != 16:
        raise ValueError("pairing key must be 16 bytes (32 hex characters)")
    return key


def cmd_dfu_auth(args: argparse.Namespace) -> int:
    try:
        pairing_key = _load_pairing_key(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    from .ble.dfu_client import DfuClient

    async def run() -> None:
        client = DfuClient(args.address, pairing_key, mtu=args.mtu,
                           timeout=args.timeout, auth_mode=args.auth,
                           bluez_path=getattr(args, "bluez_path", None))
        await client.connect()
        try:
            session = await client.authenticate()
            print(f"auth:      ok ({client.resolved_auth_mode} protocol)")
            if session is not None:
                print("session:   derived")
            print("dfu:       no command was sent")
        finally:
            await client.disconnect()

    try:
        asyncio.run(run())
    except Exception as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_dfu_flash(args: argparse.Namespace) -> int:
    data = _read(args.file)
    if args.type == dfu.FW_TYPE_FIRMWARE:
        issues = image_mod.validate(data) + dfu.check_updater_limits(data)
    else:
        # Non-firmware modules (font, resources, type 0x82, ...) have their own
        # formats; the firmware `Qq` checks do not apply.  The band's D2
        # handler still enforces each module's size limit.
        issues = [] if data else ["file is empty"]
    if issues:
        for issue in issues:
            print(f"error: {issue}", file=sys.stderr)
        return 1

    report = parse_fw(data)
    if report.signature_valid is None:
        signature = "absent (no HMFWSIGN trailer)"
    elif report.signature_valid:
        signature = "valid"
    else:
        signature = "INVALID"

    crc = dfu.firmware_crc32(data)
    print(f"file:      {args.file}")
    if report.firmware_version:
        print(f"firmware:  {report.firmware_version}")
    print(f"md5:       {hashlib.md5(data).hexdigest()}")
    print(f"size:      {len(data)} bytes")
    print(f"crc32:     0x{crc:08x}")
    print(f"signature: {signature}")
    print(f"type:      {dfu.FW_TYPE_NAMES.get(args.type, args.type)}")
    if args.type != dfu.FW_TYPE_FIRMWARE:
        print("package:   non-firmware type; Qq structural checks skipped")
    print(f"host check: {'skipped' if args.skip_validate else 'applied'}")
    print(f"mode:      {'validate only (D5), no D6/reboot' if args.validate_only else 'validate + finalize (D5, D6)'}")

    safety = dfu.flash_safety_issue(
        skip_validate=args.skip_validate,
        signature_valid=report.signature_valid,
        accept_brick_risk=args.accept_brick_risk,
    )
    if safety:
        print(f"safety:    BLOCKED — {safety}")
    elif args.skip_validate and report.signature_valid is True:
        print("safety:    valid signature; the image is sent unchanged")
    elif args.skip_validate:
        print("safety:    unsigned write accepted (--accept-brick-risk)")

    if args.skip_validate and not args.validate_only:
        print()
        print("note: the wire sequence is still D5 then D6; skipping the")
        print("      host check does not ask the band to skip anything.")
        print("      An unsigned image is untested on this firmware.")

    if args.validate_only:
        print()
        print("validate-only: the image is written to the inactive slot, then")
        print("      only D5 is sent. D6 and reboot are NOT sent, so the")
        print("      product header is untouched and the active slot still boots.")

    if not args.yes:
        print()
        print("dry run: nothing was sent. Re-run with --yes to connect and write.")
        return 0

    if safety:
        print(f"error: {safety}", file=sys.stderr)
        return 3

    if not args.address:
        print("error: --address is required for a real write", file=sys.stderr)
        return 2
    try:
        pairing_key = _load_pairing_key(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    from .ble.dfu_client import DfuClient

    def progress(done: int, total: int) -> None:
        percent = (done * 100) // total if total else 100
        print(f"\rprogress: {done}/{total} bytes ({percent}%)", end="", file=sys.stderr)

    async def run() -> None:
        client = DfuClient(args.address, pairing_key, mtu=args.mtu,
                           timeout=args.timeout, auth_mode=args.auth,
                           bluez_path=getattr(args, "bluez_path", None))
        await client.connect()
        try:
            await client.authenticate()
            note = await client.update(
                data,
                skip_validate=args.skip_validate,
                validate_only=args.validate_only,
                fw_type=args.type,
                mtu=args.mtu,
                progress=progress,
            )
            print(file=sys.stderr)
            if args.validate_only:
                print(f"validate: {note.describe()}")
            else:
                print(f"finalize: {note.describe()}")
        finally:
            await client.disconnect()

    try:
        asyncio.run(run())
    except DfuError as exc:
        print(file=sys.stderr)
        print(f"DFU stopped: {exc}", file=sys.stderr)
        if args.validate_only:
            print("validate-only: D5 rejected; the active slot and product header "
                  "are unchanged, so the band still boots the old firmware.",
                  file=sys.stderr)
        return 4
    if args.validate_only:
        print("validate-only: D5 accepted — the bypass is real. D6 was NOT sent; "
              "the product header is unchanged.")
        return 5
    print("update command completed; the band should reboot")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="miband6lab",
        description="Inspect Mi Band 6 Huami images and DA1469x flash/OTP dumps.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_huami = sub.add_parser("huami", help="describe a .fw, .res or watchface file")
    p_huami.add_argument("file")
    p_huami.add_argument("--json", action="store_true")
    p_huami.set_defaults(func=cmd_huami)

    p_flash = sub.add_parser("flash", help="analyze a DA1469x QSPI flash dump")
    p_flash.add_argument("file")
    p_flash.add_argument("--json", action="store_true")
    p_flash.set_defaults(func=cmd_flash)

    p_fw = sub.add_parser("fw", help="describe a Huami .fw container and its HMFWSIGN trailer")
    p_fw.add_argument("file")
    p_fw.add_argument("--json", action="store_true")
    p_fw.set_defaults(func=cmd_fw)

    p_otp = sub.add_parser("otp", help="inspect a DA1469x OTP dump")
    p_otp.add_argument("file")
    p_otp.add_argument("--json", action="store_true")
    p_otp.set_defaults(func=cmd_otp)

    p_nvms = sub.add_parser(
        "nvms", help="show the recovered Mi Band 6 NVMS partition map")
    p_nvms.add_argument("--json", action="store_true")
    p_nvms.set_defaults(func=cmd_nvms)

    p_dfu = sub.add_parser("dfu", help="build, inspect and send firmware images")
    dfu_sub = p_dfu.add_subparsers(dest="dfu_command", required=True)

    p_dfu_inspect = dfu_sub.add_parser(
        "inspect", help="describe an image and check its DFU framing")
    p_dfu_inspect.add_argument("file")
    p_dfu_inspect.set_defaults(func=cmd_dfu_inspect)

    p_dfu_boot = dfu_sub.add_parser(
        "check-boot",
        help="check the vector table and boot contract of a Qq image")
    p_dfu_boot.add_argument("file")
    p_dfu_boot.add_argument("--slot-size", type=_parse_int, default=bootcheck.SLOT_SIZE,
                            help="firmware slot size (default 0x2FE000)")
    p_dfu_boot.add_argument("--json", action="store_true")
    p_dfu_boot.set_defaults(func=cmd_dfu_check_boot)

    p_dfu_audit = dfu_sub.add_parser(
        "audit-modules",
        help="check that only the signed firmware type can commit a slot")
    p_dfu_audit.add_argument("file")
    p_dfu_audit.add_argument("--registry", type=_parse_int, default=None,
                             help="module registry address (default 0x194ec0, 1.0.6.20)")
    p_dfu_audit.add_argument("--ecdsa", type=_parse_int, default=None,
                             help="ECDSA verifier address (default 0x54a8c, 1.0.6.20)")
    p_dfu_audit.add_argument("--writer", type=_parse_int, default=None,
                             help="product-header writer address (default 0x53e60, 1.0.6.20)")
    p_dfu_audit.add_argument("--json", action="store_true")
    p_dfu_audit.set_defaults(func=cmd_dfu_audit_modules)

    p_dfu_build = dfu_sub.add_parser(
        "build", help="wrap a raw IVT+code payload into a Qq image")
    p_dfu_build.add_argument("payload")
    p_dfu_build.add_argument("-o", "--output", required=True)
    p_dfu_build.add_argument("--version", default="1.0.0.1")
    p_dfu_build.add_argument("--timestamp", type=_parse_int, default=0)
    p_dfu_build.add_argument("--ivt", type=_parse_int, default=0x400)
    p_dfu_build.set_defaults(func=cmd_dfu_build)

    p_dfu_patch = dfu_sub.add_parser(
        "patch", help="change the version string and repair the payload CRC32")
    p_dfu_patch.add_argument("input")
    p_dfu_patch.add_argument("-o", "--output", required=True)
    p_dfu_patch.add_argument("--version", required=True)
    p_dfu_patch.set_defaults(func=cmd_dfu_patch)

    p_dfu_ph = dfu_sub.add_parser(
        "product-header", help="build or patch a DA1469x Pp header")
    p_dfu_ph.add_argument("-o", "--output", required=True)
    p_dfu_ph.add_argument("--active", type=_parse_int,
                          help="active image address, e.g. 0x10000")
    p_dfu_ph.add_argument("--update", type=_parse_int,
                          help="update image address (default: same as active)")
    p_dfu_ph.add_argument("--from", dest="from_file",
                          help="patch an existing 4 KB Pp header")
    p_dfu_ph.add_argument("--flash", default="W25Q256JW",
                          choices=sorted(FLASH_PROFILES),
                          help="QSPI part; default is the Mi Band 6 W25Q256JW")
    p_dfu_ph.add_argument("--burstcmda", type=_parse_int)
    p_dfu_ph.add_argument("--burstcmdb", type=_parse_int)
    p_dfu_ph.add_argument("--config", type=_hex_bytes,
                          help="flash write-config command bytes, e.g. '31 02 07'")
    p_dfu_ph.set_defaults(func=cmd_dfu_product_header)

    p_dfu_scan = dfu_sub.add_parser("scan", help="list nearby BLE devices")
    p_dfu_scan.add_argument("--match", default="Mi Smart Band",
                            help="substring to match against the device name")
    p_dfu_scan.add_argument("--all", action="store_true")
    p_dfu_scan.add_argument("--timeout", type=float, default=8.0)
    p_dfu_scan.set_defaults(func=cmd_dfu_scan)

    p_dfu_preflight = dfu_sub.add_parser(
        "preflight", help="read battery and GATT services without writing")
    p_dfu_preflight.add_argument("--address", required=True)
    p_dfu_preflight.add_argument(
        "--bluez-path",
        help="BlueZ D-Bus path for a paired band that is not advertising "
             "(/org/bluez/hci0/dev_...)")
    p_dfu_preflight.add_argument("--timeout", type=float, default=25.0)
    p_dfu_preflight.add_argument(
        "--mtu", type=int, default=0,
        help="expected ATT MTU, if known (23 = 20-byte packets)")
    p_dfu_preflight.set_defaults(func=cmd_dfu_preflight)

    p_dfu_flash = dfu_sub.add_parser(
        "flash", help="send an image over BLE (dry run unless --yes)")
    p_dfu_flash.add_argument("file")
    p_dfu_flash.add_argument("--address")
    p_dfu_flash.add_argument(
        "--bluez-path",
        help="BlueZ D-Bus path for a paired band that is not advertising")
    p_dfu_flash.add_argument("--key-hex")
    p_dfu_flash.add_argument("--key-file")
    p_dfu_flash.add_argument("--type", type=_firmware_type,
                             default=dfu.FW_TYPE_FIRMWARE)
    p_dfu_flash.add_argument("--mtu", type=int, default=0,
                             help="ATT MTU; 0 = use the negotiated value")
    p_dfu_flash.add_argument("--timeout", type=float, default=30.0)
    p_dfu_flash.add_argument(
        "--auth", choices=("auto", "old", "new"), default="auto",
        help="auth protocol: old = 0x0009 (Mi Band 6 default), "
             "new = 2021 ECDH on 0x0016/0x0017, auto = pick old if present")
    p_dfu_flash.add_argument(
        "--skip-validate", action="store_true",
        help="skip the host-side signature gate; the wire is still D5 then D6")
    p_dfu_flash.add_argument(
        "--accept-brick-risk", action="store_true",
        help="allow an unsigned image through the host gate")
    p_dfu_flash.add_argument(
        "--validate-only", action="store_true",
        help="stop after D5: write the inactive slot, do not send D6 or reboot")
    p_dfu_flash.add_argument("--yes", action="store_true",
                             help="actually connect and write")
    p_dfu_flash.set_defaults(func=cmd_dfu_flash)

    p_dfu_auth = dfu_sub.add_parser(
        "auth", help="test the pairing key without sending any DFU command")
    p_dfu_auth.add_argument("--address", required=True)
    p_dfu_auth.add_argument(
        "--bluez-path",
        help="BlueZ D-Bus path for a paired band that is not advertising")
    p_dfu_auth.add_argument("--key-hex")
    p_dfu_auth.add_argument("--key-file")
    p_dfu_auth.add_argument(
        "--auth", choices=("auto", "old", "new"), default="auto",
        help="auth protocol: old = 0x0009 (Mi Band 6 default), "
             "new = 2021 ECDH on 0x0016/0x0017")
    p_dfu_auth.add_argument("--mtu", type=int, default=0)
    p_dfu_auth.add_argument("--timeout", type=float, default=25.0)
    p_dfu_auth.set_defaults(func=cmd_dfu_auth)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (DfuError, AuthError) as exc:
        print(f"dfu error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except TimeoutError:
        print("error: timed out waiting for the band", file=sys.stderr)
        return 1

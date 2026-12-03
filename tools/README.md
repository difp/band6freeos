# Host tools

`miband6lab` inspects Huami images and DA1469x flash/OTP dumps on the host,
builds and patches firmware images, and can send them over BLE. Analysis needs
only the Python standard library. A live DFU also needs `bleak` and
`cryptography`:

```sh
cd tools
python3 -m venv .venv-ble
. .venv-ble/bin/activate
pip install -e '.[ble]'
```

Then `miband6lab` is on `PATH` and the `PYTHONPATH=src` prefix is optional.

## Run the tests

```sh
cd tools
python3 -m unittest discover -s tests -v
```

The suite builds synthetic fixtures in memory. It does not include Xiaomi
firmware and does not need a device.

## Use

```sh
cd tools
PYTHONPATH=src python3 -m miband6lab --version

# A .fw, .res or watchface file
PYTHONPATH=src python3 -m miband6lab huami path/to/file.fw
PYTHONPATH=src python3 -m miband6lab huami path/to/file.fw --json

# A Huami .fw container: Qq header, payload, HMFWSIGN trailer
PYTHONPATH=src python3 -m miband6lab fw path/to/firmware.fw

# A full QSPI dump: product headers, image headers, CRCs, markers, entropy
PYTHONPATH=src python3 -m miband6lab flash path/to/flash.bin

# An OTP dump: SECURE_BOOT, FORCE_DEBUGGER_OFF, dev-mode disable
PYTHONPATH=src python3 -m miband6lab otp path/to/otp.bin

# DFU: inspect, audit, build, patch and (dry run) send
PYTHONPATH=src python3 -m miband6lab dfu inspect path/to/firmware.fw
PYTHONPATH=src python3 -m miband6lab dfu audit-modules path/to/firmware.fw
PYTHONPATH=src python3 -m miband6lab dfu build payload.bin -o custom.fw
PYTHONPATH=src python3 -m miband6lab dfu patch firmware.fw -o out.fw --version 1.0.6.21
PYTHONPATH=src python3 -m miband6lab dfu scan
PYTHONPATH=src python3 -m miband6lab dfu preflight --address AA:BB:CC:DD:EE:FF
PYTHONPATH=src python3 -m miband6lab dfu auth --address AA:BB:CC:DD:EE:FF \
    --key-file authkey.txt --auth old
PYTHONPATH=src python3 -m miband6lab dfu auth --address FF:F2:93:A3:A5:A3 \
    --key-file authkey.txt --auth new \
    --bluez-path /org/bluez/hci0/dev_FF_F2_93_A3_A5_A3
PYTHONPATH=src python3 -m miband6lab dfu flash out.fw --skip-validate
PYTHONPATH=src python3 -m miband6lab dfu flash out.fw --skip-validate \
    --address AA:BB:CC:DD:EE:FF --key-file authkey.txt --yes
```

`dfu flash` does a dry run unless `--yes` is given. `--skip-validate` only
turns off the **host-side** signature gate: the wire sequence is always
`D5 → D6`, and the band's own ECDSA check in `D5` still runs. A modified image
is therefore expected to be rejected by the band; see
`../docs/signature-and-bypass.md`. Treat an unsigned write as unproven and
keep it on a sacrificial band.

For non-firmware modules (`--type resources-compressed` is `0x82`; also fonts,
resources and watchfaces) the `Qq` structural checks do not apply: the file is
sent as is and the band's own `D2`/`D5` enforce the module's size limit and
CRC. `--validate-only` still stops after `D5`, so no `D6`/finish runs.

`dfu auth` only runs the pairing handshake: no DFU command is sent and the
flash is not touched. Use it to tell "wrong key" (status `0x04`/`0x07`) from
"link dropped" (timeout). `--auth auto` (the default for `flash`) picks the
legacy `0x0009` path when present; Mi Band 6 has both `0x0009` and the 2021
`0x0016`/`0x0017` pair, but uses `0x0009` unless "New Auth Protocol" is on.

A paired band stops advertising while BlueZ or a phone holds it, so
`BleakClient(address)` can report "device not found" even though BlueZ knows
it. Pass `--bluez-path /org/bluez/hci0/dev_<address>` (from
`bluetoothctl info`) to `preflight`, `auth` or `flash` to connect to the
existing `Device1` object without a scan. The Mi Band 6 rejects legacy auth
with `0x07` on current firmware; use `--auth new`.

On Linux the band may require an SMP passkey confirmation before GATT works.
If `journalctl -u bluetooth` shows `No agent available for request type 2`,
start the agent in one terminal before connecting:

```sh
python3 scripts/ble-agent.py F5:5C:81:92:FC:34 --seconds 120
```

It prints the passkey it confirms; check that it matches the code on the
band. The script uses the system `dbus` and PyGObject packages, which are
already present on a desktop Linux install.

Or install it in a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
miband6lab --version
```

## What is checked

| Module | Input | Checks |
|---|---|---|
| `huami.py` | `.fw`, `.res`, `UIHH` watchface | header, version, resource version, product, watchface sizes, CRC-16 and CRC-32 |
| `fw.py` | Huami `.fw` container | `Qq` image, payload CRC, `HMFWSIGN` trailer, packed versions, ECDSA secp256k1 signature verification |
| `secp256k1.py` | raw `r \|\| s` signature | ECDSA verification with the Huami public key |
| `image.py` | payload or `.fw` | `Qq` image builder, version patch, payload CRC32 repair, trailer handling |
| `dfu.py` | firmware bytes | 2020 DFU command framing, notifications, block splitting, CRC-16 |
| `ble/` | live device | legacy `0x0009` AES auth and 2021 sect163r2 ECDH auth, chunked framing, authenticated DFU client |
| `da1469x.py` | QSPI flash dump | `Pp` product header, active/update addresses, `Qq` image headers, TLV sections, image CRC-32, Huami markers, erased/high-entropy blocks |
| `otp.py` | 4 KB OTP dump | config-script commands, `SECURE_BOOT_REG`, sticky debug-disable bits, dev-mode disable, product-header address |

## Formats and sources

The layouts follow the public DA1469x datasheet and the open-source
implementations that already parse them:

- Gadgetbridge `MiBand6FirmwareInfo` (firmware header, CRC-16, version marker);
- Gadgetbridge `HuamiFirmwareInfo` (`HMRES`/`NERES`, `UIHH`, product string);
- `watchface-js` (`UIHH_MIBAND` 87-byte header);
- `ezFlashCLI` (`Pp` product header, `Qq` image header, OTP registers);
- Renesas DA1469x datasheet (flash layout, `SECURE_BOOT_REG`).

The `Qq` builder was cross-checked against `ezFlashCLI` 1.0.29; field-by-field
layout and the remaining gaps are in
[`../docs/image-format.md`](../docs/image-format.md).

Unknown input is reported as `unknown` instead of guessed. A real dump is the
first chance to validate these parsers against vendor data; keep the dump
private and compare the reported CRCs with the boot ROM's behaviour.

## Limitations

- Signature verification proves that a file came from Huami. It does not prove
  that the bootloader accepts an unsigned image; that is still untested.
- The image CRC is checked over the payload at `image + IVT offset`. Some
  vendor images may use a different range; the report shows `unchecked` when
  the range is outside the dump.
- OTP parsing recognizes the documented command words. Unknown words are shown
  as register writes, not silently dropped.
- The watchface parser reads the header only; it does not decode parameters or
  images.

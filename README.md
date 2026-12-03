# Mi Band 6 Open

An open-source firmware and tooling project for the Xiaomi Mi Band 6
(`XMSH15HM`, Dialog/Renesas **DA14697**).

The current goal is a port of **RebbleOS** (the FreeRTOS-based Pebble firmware
reimplementation) to the DA14697, starting with a board-support/"BIOS" layer.
The earlier Zephyr + LVGL board remains in the tree as a DA1469x bring-up
reference; the shared host tooling (image builder, DFU client, flash layout)
is reused by both.

> Status: **host side ready; official image re-flashed over BLE; BLE install
> path proven offline**. The Huami image format, the ECDSA signature and the
> DA1469x boot chain are analyzed. On 2026-11-28 the official `1.0.6.20` was
> written through authenticated DFU (`D5 → D6`) and the band still boots it.
> The stock DFU verifies the signature itself, so it cannot install a custom
> image, but the `0x82` decompressor overflow can: the RAM handoff and the
> persistent install both pass offline. The CMAC controller image was found
> inside the stock payload (`0x15260c`) and documents HCI as its M33
> interface, so the MIT host + CMI/HCI path is open; the shared-memory ring
> format is specified and the remaining work is the MIT driver plus one
> packet-format confirmation. The MIT OS skeleton now brings the controller
> up, advertises, runs a GATT server (GAP, Device Information, vendor
> control/telemetry with notify/CCCD) and restarts advertising after a
> disconnect — all host-tested, not yet run on the band. The safest live
> path is now built end to end offline: the OS links at `0x20060000`,
> uploads over the proven `0x0032` gate in 8-byte `M6B`/`W` blocks, and is
> started from SRAM with no flash, `Pp` or counter writes; a fault requests
> a reset back into stock. Live run is awaiting owner approval. RebbleOS
> port data collection: [docs/rebbleos-port.md](docs/rebbleos-port.md).

## Read this first

- [STATUS.md](STATUS.md) — what is done and what is blocked.
- [docs/rebbleos-port.md](docs/rebbleos-port.md) — RebbleOS port: HAL contract, gaps, data to collect.
- [docs/rebbleos-design.md](docs/rebbleos-design.md) — the chosen solutions: boot, BLE, display, input, flash, toolchain.
- [docs/ble-path.md](docs/ble-path.md) — BLE limits, licenses, OTA and rollback.
- [docs/cmi-hci-transport.md](docs/cmi-hci-transport.md) — CMI/HCI wire format for the factory CMAC.
- [docs/first-session.md](docs/first-session.md) — the one-page bench checklist.
- [docs/no-open-path.md](docs/no-open-path.md) — what is possible without opening the band.
- [docs/signature-and-bypass.md](docs/signature-and-bypass.md) — the signature scheme and why DFU cannot be bypassed.
- [docs/boot-chain.md](docs/boot-chain.md) — what the ROM checks at boot (and why `HMFWSIGN` is not checked).
- [docs/flash-layout.md](docs/flash-layout.md) — the two firmware slots and where an update is written.
- [docs/hardware.md](docs/hardware.md) — known BOM, unknowns, test-pad worksheet.
- [docs/diagnostics.md](docs/diagnostics.md) — safe step-by-step bring-up.
- [docs/architecture.md](docs/architecture.md) — firmware design.
- [docs/safety.md](docs/safety.md) — brick, ESD, legal and ethical rules.
- [docs/bringup-plan.md](docs/bringup-plan.md) — phases and exit criteria.

## Repository layout

```
docs/                 hardware, diagnostics, architecture, decisions
firmware/             out-of-tree Zephyr board + application skeleton
  boards/renesas/miband6/
  app/
scripts/              bootstrap, build, J-Link templates
tools/                host-side image/dump analysis (Python, stdlib only)
experiments/          lab log template
```

## Host tools

The Python tools do not need the device. They parse Huami `.fw`/`.res`/watchface
files and DA1469x flash images, so the first dump can be understood immediately.

```sh
cd tools
python3 -m unittest discover -s tests -v   # 189 tests, synthetic fixtures
PYTHONPATH=src python3 -m miband6lab huami path/to/file.fw
PYTHONPATH=src python3 -m miband6lab fw    path/to/firmware.fw
PYTHONPATH=src python3 -m miband6lab dfu inspect firmware.fw
PYTHONPATH=src python3 -m miband6lab dfu preflight \
    --address C9:6E:05:88:E1:97
# paired band that is not advertising (BlueZ path from "bluetoothctl info"):
PYTHONPATH=src python3 -m miband6lab dfu preflight \
    --address FF:F2:93:A3:A5:A3 \
    --bluez-path /org/bluez/hci0/dev_FF_F2_93_A3_A5_A3
PYTHONPATH=src python3 -m miband6lab nvms
PYTHONPATH=src python3 -m miband6lab flash path/to/dump.bin
PYTHONPATH=src python3 -m miband6lab otp   path/to/otp.bin
```

Live BLE needs `bleak`; `dfu auth`/`dfu flash` also need `pycryptodome`.
Offline parsing and the unit tests have no third-party dependencies. See
[tools/README.md](tools/README.md).

## Firmware build

The Zephyr build is not wired to real pins yet. It is a scaffold that must be
completed after the teardown. See [firmware/README.md](firmware/README.md).

```sh
./scripts/bootstrap-zephyr.sh          # fetches west + Zephyr, checks host tools
./scripts/build-firmware.sh            # miband6, XIP image
MODE=ram ./scripts/build-firmware.sh   # miband6, SRAM image for GDB
MODE=zero ./scripts/build-firmware.sh  # link at 0, Huami boot model
WRAP=1 ./scripts/build-firmware.sh     # also emit zephyr.fw
BOARD=da1469x_dk_pro ./scripts/build-firmware.sh   # dev-kit smoke test
```

The toolchain is installed in this workspace (Zephyr `main`, SDK 1.0.1) and
XIP, RAM, base-0 and dev-kit builds pass. See
[docs/toolchain.md](docs/toolchain.md).

## The stopping point

The host side is ready, and the official image has been re-flashed over BLE
(2026-11-28). The band checks the Huami signature itself in `D5`, so the
`start -> data -> upgrade` path cannot carry a custom image without the Huami
private key. A custom image needs SWD on an opened band (or a vulnerability
in the stock firmware; the ECDSA check itself is sound).

Before any further write, have:

1. the 16-byte pairing key from the paired phone;
2. the band's MAC (it must be advertising);
3. an accepted brick risk — recovery without opening is not guaranteed.

## License

Host tools and original code are MIT. Documentation is CC BY 4.0. The firmware
image is kept MIT-compatible: neographics and libpebble2 are MIT, FreeRTOS is
upgraded to 11 (MIT), and btstack is replaced with NimBLE (Apache-2.0). The
Renesas BLE SDK and CMAC firmware are proprietary and are not part of the MIT
build. Vendor firmware, resources and keys are not distributed here.

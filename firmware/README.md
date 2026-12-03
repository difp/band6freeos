# Firmware

Out-of-tree Zephyr board and application for the Xiaomi Mi Band 6 (DA14697).

> **Pre-hardware.** The board file compiles (XIP, RAM and `da1469x_dk_pro`
> builds pass), but the pin mapping is empty. Do not flash a band with it.

The host setup, including a no-root toolchain install, is in
[`../docs/toolchain.md`](../docs/toolchain.md).

## Layout

```
boards/renesas/miband6/     out-of-tree board (DTS, defconfig, docs)
app/                        diagnostic application
app/prj.conf                console, GPIO, logging
app/ram.conf                CONFIG_XIP=n overlay for the RAM experiment
```

## Build

```sh
../scripts/bootstrap-zephyr.sh
../scripts/build-firmware.sh
MODE=ram ../scripts/build-firmware.sh
MODE=zero ../scripts/build-firmware.sh # link at 0, Huami boot model
MODE=stage1 WRAP=1 ../scripts/build-firmware.sh  # read-only stage-1 test image
WRAP=1 ../scripts/build-firmware.sh   # also emit build/.../zephyr.fw
```

`MODE=xip` (default) links at `0x16010000`; `MODE=zero` links at `0` and
matches the official firmware, which the DA1469x booter remaps to address
zero. The zero build is the one intended for a Huami DFU image.
`MODE=stage1` is `MODE=zero` plus the read-only stage-1 diagnostic: it
reads `Pp`, resolves the slots and reports the boot decision, but its
`program`/`erase` callbacks always fail, so the image cannot write flash.
`MODE=stage1 STAGE1_WRITE=1` additionally links the QSPI write HAL. That
build still refuses every write until `stage1_diag_arm(1)`, and `main()`
never arms it, so it also boots inert. Do not run the armed path without
separate owner approval.
See [`../experiments/2026-12-02-stage1-image/`](../experiments/2026-12-02-stage1-image/README.md)
and [`../experiments/2026-12-02-qspi-write/`](../experiments/2026-12-02-qspi-write/README.md).

With `WRAP=1` the script also emits `zephyr.fw` and runs
`miband6lab dfu check-boot` on it. That check is part of the build because a
structurally broken image is a brick: it verifies the `Qq` header and CRC32,
that the image fits one `0x2FE000` slot, that word 0 is a stack pointer inside
SRAM, that word 1 is a Thumb reset handler inside the payload (base-0) or the
QSPI window (XIP), and that the exception vectors are Thumb addresses. A
failure stops the build; do not bypass it.

The checker is calibrated against the official image:

```sh
PYTHONPATH=../tools/src python3 -m miband6lab dfu check-boot PANGU_L_1.0.6.20.fw
# model: base-0, stack 0x20034578, entry 0x32d, boot contract: PASS
```

`BOARD` and `ZEPHYR_DIR` can be overridden:

```sh
BOARD=da1469x_dk_pro ../scripts/build-firmware.sh
```

The dev-kit build is the smoke test: it proves the workspace and toolchain
before the band board is complete.

Zephyr **v4.2.0 or newer** is required: v4.1.0 does not know the `da14697`
SoC. The pinned versions and the two host gotchas (CMake 4.x, paths with
spaces) are in [`../docs/toolchain.md`](../docs/toolchain.md).

`MODE=zero WRAP=1` is the candidate for the band. It currently produces a
47,540-byte `zephyr.fw` (payload 46,516 B, CRC32 `0xa110f724`, stack
`0x20002568`, entry `0x2245`) that passes `dfu check-boot`. It is still not
flashable over BLE: the band verifies `HMFWSIGN` in `D5`, and this image has
no Huami signature. The `Pp` product header is built by
`dfu product-header` for an SWD/dev-kit write; over BLE the stock updater
patches the real header itself. Format and base-0 details:
[`../docs/image-format.md`](../docs/image-format.md).

## What the board file does and does not do

Does:

- selects `SOC_DA14697`, 512 KB SRAM;
- maps the 32 MB QSPI flash with a product-header sector, two provisional
  4 MB app slots (the official image is 2.3 MB) and a 1 MB storage partition;
- enables GPIO, the watchdog, the RTC and a 115200 UART console;
- documents where the panel, touch, IMU and PPG nodes will go.

Does not:

- know any pin numbers (the pinctrl file is empty on purpose);
- enable the LCDC or MIPI DBI;
- enable BLE (the HCI node and the Renesas blob are not validated);
- write a DA1469x product header. `MODE=xip` links at `0x16010000`
  (`CONFIG_FLASH_LOAD_OFFSET=0x10000`) to match `slot0_partition`;
  `MODE=zero` links at 0 and matches the official firmware's boot model.
  The product-header route itself is still unverified; validate it on the dev
  kit before the band.

## First image

`app/src/main.c` prints the board, SoC, SRAM and flash sizes, then a heartbeat
once per second. It is small enough to fit in SRAM and is meant to be loaded
through GDB with `MODE=ram`, not flashed.

The next milestones are in `../docs/bringup-plan.md`. The immediate one is
Phase C: open the band, map the pads, dump OTP and flash, and decide whether
the device is open enough to continue.

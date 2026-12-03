# ADR 0003: Use RebbleOS (FreeRTOS-Pebble) as the firmware base

- Status: accepted (supersedes 0001)
- Date: 2026-11-28

## Context

The project goal changed: instead of a new UI firmware, the target is
**RebbleOS** — the open reimplementation of the Pebble firmware, based on
FreeRTOS, binary-compatible with Pebble apps and radio-compatible with Pebble
phone clients (`github.com/pebble-dev/RebbleOS`, formerly
`FreeRTOS-Pebble`).

ADR 0001 chose Zephyr for a Zephyr + LVGL firmware. RebbleOS cannot run on
Zephyr: it is built on FreeRTOS, has its own HAL and its own Pebble
compatibility layer. Keeping both as the "firmware base" would split the
effort.

The DA1469x facts are unchanged: Cortex-M33, 512 KB SRAM, 32 MB QSPI,
integrated BLE controller on a CMAC core, image installed through a `Qq`
container and a product header.

## Decision

Use RebbleOS as the firmware base. The port consists of:

1. `hw/chip/da1469x` — clocks, QSPI/XIP, GPIO, I2C, SPI, DMA, RTC, WDT, LCDC;
2. `hw/platform/miband6` — display, touch-to-buttons mapping, power, vibrate,
   BLE shim;
3. a FreeRTOS Cortex-M33 port (`GCC/ARM_CM33_NTZ`, FreeRTOS ≥ 10.2) or the port
   from the Renesas SDK;
4. a base-0 `Qq` image built with the existing `miband6lab` tooling.

The existing Zephyr board is kept as a DA1469x bring-up reference (clock and
QSPI init, dev-kit smoke build), not as the runtime.

The concrete v1 choices (boot, BLE, display, input, toolchain) are in
[ADR 0004](0004-rebbleos-v1.md); the MIT-only policy and the BLE/OTA revision
are in [ADR 0005](0005-mit-ble-ota.md).

## Consequences

- The HAL contract is small (~20 `hw_*` functions), but the drivers are not:
  panel, touch, QSPI write with XIP suspended, and BLE.
- BLE is the main risk: RebbleOS expects HCI to a CC256x or a Nordic SoftDevice.
  The band's controller is a CMAC whose factory image ships inside the stock
  payload and exposes HCI; the chosen path is an MIT host (NimBLE) plus a
  clean-room CMI/HCI transport that loads that image from the untouched stock
  slot. A vendor SDK (proprietary) and an external nRF52 with an open stack
  remain fallbacks; a v1 without BLE was rejected by the user.
- The display is 152×486 AMOLED versus Pebble's 144×168; a scaling/letterbox
  decision is part of the UI port.
- A custom image cannot be installed through the stock DFU (the band verifies
  `HMFWSIGN`), but it can be installed over BLE through the `0x82`
  decompressor overflow; SWD on a dev kit or a sacrificial band remains the
  bring-up fallback. After that, a custom BLE OTA is possible.
- Licensing needs review: RebbleOS and neographics are MIT, but FreeRTOS 9 is
  GPLv2 + exception and btstack is BSD-3 with a non-commercial clause. The
  Pebble resources have unclear terms.

## Alternatives

1. **Stay on Zephyr + LVGL** (ADR 0001) — rejected: does not provide Pebble app
   or phone compatibility, which is now the goal.
2. **RebbleOS on top of Zephyr** — rejected: RebbleOS is FreeRTOS-based and
   owns the hardware through its own HAL.
3. **Two-stage "BIOS" + RebbleOS** — deferred: the DA1469x ROM already selects
   a slot via the product header, so a separate boot manager only adds a
   recovery console. Revisit if A/B recovery becomes necessary.

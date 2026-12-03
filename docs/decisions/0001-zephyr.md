# ADR 0001: Use Zephyr as the firmware base

- Status: superseded by [0003](0003-rebbleos.md)
- Date: 2026-11-27

## Context

The Mi Band 6 uses a Dialog/Renesas DA14697 (Cortex-M33, 512 KB SRAM, external
QSPI flash, BLE controller on a CMAC core). The stock firmware is proprietary and
there is no public custom firmware.

## Options

1. **Zephyr** — upstream SoC support, BLE host, display/LCDC, PM, LVGL, active
   community.
2. **FreeRTOS + Renesas SDK10** — vendor-supported, but heavier vendor lock-in
   and a smaller open ecosystem for UI.
3. **NuttX** — used by newer Xiaomi bands (Vela), but no DA1469x port found.
4. **Bare metal** — smallest, but reimplementing BLE and power management is not
   realistic.
5. **Parasitic code on stock firmware** — no full port, but needs a 0-day and is
   fragile.

## Decision

Use Zephyr. It already builds for `da1469x_dk_pro` / `da14695_dk_usb` and has a
`SOC_DA14697` configuration. The BLE controller is a vendor blob, which is an
accepted exception; the application and drivers remain open.

Keep the parasitic path as a research fallback only. Do not depend on it.

## Consequences

- We inherit Zephyr's device tree and Kconfig model; the board port is explicit.
- We must write/port drivers for the panel, touch, MAX86170B, and board power.
- We must validate the DA1469x BLE blob and PM on the dev kit before the band.
- If Zephyr's DA1469x support is insufficient, fall back to the Renesas SDK10 for
  a proof of concept, then decide again.

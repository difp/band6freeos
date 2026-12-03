# ADR 0004: RebbleOS v1 scope and port decisions

- Status: accepted; decisions 1 (partly) and 2 superseded by
  [0005](0005-mit-ble-ota.md)
- Date: 2026-11-28

## Context

ADR 0003 moved the firmware base to RebbleOS. The port has four decisions that
shape the whole implementation: boot architecture, BLE, display/input, and the
hardware target. The detailed analysis is in
[docs/rebbleos-design.md](../rebbleos-design.md).

## Decision

1. **Boot:** one base-0 image in a firmware slot; the DA1469x ROM and the
   product header are the boot manager. No separate "BIOS" stage in v1.
   A recovery mode lives inside the RebbleOS image.
2. **BLE:** v1 ships without BLE (watch-only). A Dialog/Renesas SDK-based
   GATT port is a separate research track; an external HCI module is the
   fallback.
3. **Display:** render RebbleOS at 144×168, 1:1, and use the remaining
   vertical space for an on-screen button bar and status. Convert to RGB565
   in bands; keep the 8-bit 24 KB framebuffer.
4. **Input:** touch gestures map to Up/Down/Select/Back; the bottom bar
   provides the same four buttons on screen.
5. **Target:** core bring-up on a DA14695 USB dev kit; panel, touch and PMU
   on a sacrificial band over SWD. The main band is not opened.

## Consequences

- v1 is useful as a watch but cannot talk to a phone.
- The port does not depend on the proprietary BLE stack or on a separate
  bootloader.
- Pebble apps keep their 144×168 layout; the band's extra screen area is used
  by the platform, not by apps.
- Recovery without SWD is still not guaranteed; a known-good image stays in
  the other slot.

## Alternatives

- Separate BIOS/boot manager: deferred until a recovery channel exists and
  automatic rollback is required.
- Emulated HCI over the Dialog stack: rejected in favour of a direct GATT
  port (less code, fewer unsupported HCI corners).
- Non-uniform scaling to 152×486: rejected (distortion).
- Native 152×486 UI: rejected for v1 (breaks app compatibility).

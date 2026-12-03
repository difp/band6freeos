# Bring-up plan

Each phase has an exit criterion. Do not start the next phase until the current
one is recorded.

## Phase A — desktop preparation (no device)

- [x] Reconstruct BOM and datasheet links.
- [x] Build host-side image/dump parsers with tests (40 passing).
- [x] Create Zephyr board and app skeleton.
- [x] Create bootstrap/build scripts and read-only J-Link/GDB templates.
- [x] Build `hello_world` for `da1469x_dk_pro` (toolchain validation).
      2026-11-29: Zephyr v4.2.0 + SDK 0.17.0 + CMake 3.31.6, 24,840 B flash,
      9,312 B RAM, `zephyr.elf` linked. CMake 4.4 breaks Zephyr's
      `FindZephyr-sdk.cmake` (empty `if()` argument), so the build uses the
      3.31 wheel.
- [x] Build the `miband6` board skeleton (compile only).
      2026-11-29: XIP at `0x16010000` and base-0 at `0` both link;
      `text 45,576`, `data 940`, `bss 9,239`. The base-0 build wraps to a
      47,540-byte `Qq` image (payload 46,516, CRC32 `0xa110f724`) and passes
      `dfu check-boot` (stack `0x20002568`, entry `0x2245`).

Exit: reproducible build commands and a green test run. **Met 2026-11-29**
(`174` tests, hello-world and both board variants build).

## Phase B — dev kit bring-up (no band)

Needs a DA1469x dev kit.

- [ ] Flash Zephyr `hello_world`; confirm UART output.
- [ ] Run a BLE peripheral sample; confirm advertising and connection.
- [ ] Run the display sample on the dev kit panel (if available).
- [ ] Measure boot current and idle current.
- [ ] Test the J-Link scripts and recovery flow.

Exit: Zephyr + BLE + display + debugger work on known-good hardware.

## Phase C — band reconnaissance (device required)

- [ ] Open the band, photograph the PCB, identify chips.
- [ ] Map test pads (SWD, UART, GND, VBAT).
- [ ] Connect J-Link under reset; record IDCODE.
- [ ] Dump OTP and flash twice; compare hashes.
- [ ] Analyze dump with `miband6lab`; confirm product/image headers.
- [ ] Determine OTP security state.

Exit: a complete, verified dump and a go/no-go decision.

## Phase D — RAM boot (device required)

- [ ] Build a minimal image for the measured SRAM map.
- [ ] Load into RAM via J-Link; run; observe a GPIO/UART heartbeat.
- [ ] Power-cycle; confirm stock firmware still boots.

Exit: code execution without modifying flash.

## Phase E — display and touch (device required)

- [ ] Capture the stock display init sequence.
- [ ] Replay it from Zephyr; fill the screen.
- [ ] Bring up touch and read coordinates.
- [ ] Add LVGL and a simple screen.

Exit: a readable UI on the real panel.

## Phase F — BLE and companion

- [ ] Custom GATT service: time, battery, notification.
- [ ] Companion app or Gadgetbridge fork connects.
- [ ] DFU path with A/B slots and rollback.

Exit: phone-to-band round trip.

## Phase G — productization

- [ ] Sensors, activity, sleep, alarms.
- [ ] Power measurements and optimization.
- [ ] Recovery documentation.
- [ ] Release image, tools, and sources.

Exit: a usable open firmware, not a demo.

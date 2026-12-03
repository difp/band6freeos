# Firmware architecture

Base: **Zephyr RTOS**. Rationale and alternatives: [decisions/0001-zephyr.md](decisions/0001-zephyr.md).

## Why Zephyr

- Upstream support for the DA1469x family, including `SOC_DA14697`.
- BLE host stack, HCI driver for the CMAC, and a vendor controller blob.
  In the MIT build the controller image is device-resident (read from the
  untouched stock slot, not redistributed) and the HCI driver is MIT; the
  wire format is in [cmi-hci-transport.md](cmi-hci-transport.md).
- Display (LCDC, MIPI DBI), GPIO, I2C, SPI, PM, watchdog, crypto.
- LVGL integration and a large driver ecosystem.
- Device tree and Kconfig make the board port explicit and reviewable.

The BLE **controller** is a Renesas binary blob (`west blobs fetch hal_renesas`).
The application, drivers, UI, and tools are open source. This limitation is
documented and accepted.

## Resource budget

| Resource | Budget | Notes |
|---|---|---|
| SRAM | 512 KB total | Leave headroom for BLE, display buffers, heap |
| Framebuffer | 2 × ~20 KB | Partial strips, not a full 152×486×2 frame |
| Full frame (RGB565) | 147 KB | Possible, but expensive; use only for screenshots |
| Flash | 32 MB QSPI | A/B slots + resources + logs |
| App slot | 1–2 MB | Enough for Zephyr + LVGL + app |
| Resources | rest | Fonts, icons, watchfaces, language packs |

LVGL configuration:

- 16-bit color, `LV_Z_BITS_PER_PIXEL=16`.
- Partial rendering in horizontal strips (e.g., 152 × 32 = 9.7 KB per buffer).
- Double buffering only if the LCDC path needs it.
- Avoid full-screen transparency and large gradients on the first port.

## Tasks and modules

```
main
├── ui          LVGL display, screens, watchface renderer
├── input       touch (TMA525), gestures
├── sensors     LSM6DSOWTR, MAX86170B
├── power       battery, charger, PM, sleep
├── storage     littlefs on QSPI, resource packs
├── ble         GATT service, DFU, notifications
└── system      settings, time, alarms, logs
```

Guidelines:

- C/C++ only. No JS or MicroPython on the device.
- Static app registry; no dynamic loading in v1.
- UI and BLE in separate threads; pass small messages, not buffers.
- All hardware constants live in one header per peripheral with a source note.
- Every driver must have a “not present” path so the same app builds on the dev
  kit and on the band.

## Display

The DA1469x has a parallel/SPI LCD controller with DMA. The panel is a Visionox
AMOLED, 152×486, but the driver IC is not publicly identified.

Bring-up order:

1. Read the panel FPC marking and any datasheet/init table available.
2. Capture the stock boot sequence with a logic analyzer on the display bus.
3. Replay the init sequence from Zephyr using the LCDC or MIPI DBI driver.
4. Fill the screen with a solid color, then a test pattern.
5. Add LVGL and partial flush.

Do not assume the dev kit panel driver works. The panel IC and bus mode must be
confirmed.

## Touch

TMA525 is an I2C capacitive controller on the display FPC. Needs:

- I2C address (from datasheet or bus scan);
- interrupt GPIO;
- report format and coordinate transform for 152×486;
- sleep/wake sequence.

## Sensors

- **LSM6DSOWTR**: accelerometer + gyro, I2C or SPI. Zephyr may already have a
  compatible ST driver; verify the WHO_AM_I and FIFO configuration.
- **MAX86170B**: optical AFE. No mainline Zephyr driver. Start with a minimal
  I2C driver: read FIFO, configure LED currents, detect a heartbeat. SpO2
  calibration is out of scope for v1.

## BLE and companion

Two options:

1. **Custom GATT service** (recommended for v1): time sync, notifications,
   battery, sensor stream, DFU. A small companion app or a Gadgetbridge fork.
2. **Huami-compatible protocol**: reuse stock Gadgetbridge. Requires FEE0
   service, pairing key/auth challenge, and a compatible command subset. More
   work and more reverse engineering.

Start with the custom service. Add Huami compatibility only after the firmware
is stable.

## Storage and updates

- littlefs on the QSPI flash for settings, resources, and logs.
- A/B application slots; never overwrite the running slot.
- Image format: DA1469x product header + image header + payload (see
  `tools/src/miband6lab/da1469x.py`).
- OTA over BLE or wired SWD. A recovery mode must be reachable without opening
  the band; if that is impossible, document the wired recovery procedure.

## Power

- Tickless idle and DA1469x PM states.
- Display off and touch sleep when idle.
- Sensor FIFO + interrupt-driven sampling; no busy polling.
- Measure mA in: boot, idle screen on, idle screen off, BLE connected, HR active.
- Battery life is a later milestone. The first prototype is allowed to be worse
  than stock, but it must be measured.

## Non-goals for v1

- Full Huami cloud compatibility.
- Medical-grade SpO2.
- NFC payments.
- Custom watchface scripting.
- OTA without a wired recovery path.

# Hardware

Device: Xiaomi Mi Smart Band 6, model `XMSH15HM`, 2021.
SoC: **Dialog/Renesas DA14697** (SmartBond DA1469x family).

## Known BOM

From the 52audio and eWise teardowns (NFC variant):

| Part | Function | Package / notes |
|---|---|---|
| Dialog **DA14697** | Cortex-M33 + CMAC (Cortex-M0+) BLE SoC, PMU, charger, LCDC | Main board |
| Winbond **W25Q256JW** | 32 MB (256 Mbit) QSPI NOR flash | System + resources |
| Maxim **MAX86170B** | Optical AFE for PPG / SpO2, 4 LED drivers, 20-bit ADC | Sensor module |
| ST **LSM6DSOWTR** | 6-axis accelerometer + gyroscope | Main board; firmware also supports BMI260 and an ICM part |
| Parade **TMA525** | Capacitive touch controller | On display FPC; firmware code uses **CYTTSP5** — verify your unit |
| Visionox **AMOLED** | 1.56", 152 × 486, 326 ppi, up to 450 nits | Panel + touch assembly; firmware also lists BOE and Tianma panels |
| NXP NFC controller | NFC (NFC variant only) | Main board |
| TI **TPS7A0318** | 1.8 V LDO | Main board |
| SGMICRO LED driver | Haptics/indicator? | Main board |

The non-NFC variant lacks the NXP NFC part; SoC, flash, sensors and panel are
expected to be the same. Verify markings on your own board.

## Component variants seen in the official firmware

The `1.0.6.20` payload contains drivers for several pin-compatible parts, so
the band was built with multiple suppliers. Strings found in `payload.bin`
(2026-11-28):

| Function | Variants in the firmware | Note |
|---|---|---|
| Display IC | `NT37350`, `RM69091`, `RM69092` | three DDIC options |
| Panel | `boe_dpte`, `boe_jxtxd`, `shtianma_dpte`, `shtianma_whtianma`, `ksvisionox_dpte`, `ksvisionox_jxtxd`, `ksvisionv_zhanrui` | supplier + panel code |
| Touch | `CYTTSP5` (Cypress TrueTouch Gen5) | the teardown says TMA525; verify your unit |
| IMU | `LSM6DSO`, `BMI260`, `ICM` | multi-source |
| PPG | `MAX8617X` | matches MAX86170B |
| Flash | `W25Q256`, `GD25LQ256` | both 32 MB, QSPI |

The display strings sit together with `[LCD]id`, `Lcd ID 0x%x IC 0x%x` and
`lcd id test 0x%x`, so the firmware reads an ID and selects the panel/DDIC
pair at boot. A port must do the same or hard-code the part found on the
actual unit. Raw strings and commands:
[experiments/2026-11-28-fw-strings](../experiments/2026-11-28-fw-strings/README.md).

## SoC facts (DA1469x datasheet)

- Cortex-M33 up to 96 MHz, single-precision FPU, 8-region MPU.
- CMAC: Cortex-M0+ core dedicated to the BLE controller.
- 512 KB data SRAM, 16 KB cache SRAM, 128 KB ROM, 4 KB OTP.
- External QSPI flash via 16 KB 4-way cache; separate QSPI PSRAM interface.
- Parallel/SPI LCD controller with DMA.
- SIMO buck DC-DC, charger, PMU; no separate PMIC required.
- 3× UART (one ISO7816), 2× SPI, I2C, 4× timers, AES-256/SHA/TRNG.
- SWD: `M33_SWDIO` / `M33_SWCLK`; CMAC has its own SWD pair.
- The boot ROM cannot boot an image whose product header or active partition
  is above 0x1000000 (the first 16 MB of QSPI). The flash is 32 MB, but keep
  every bootable image below that boundary.
- OTP is readable at `0x10080000` (same physical memory as the controller at
  `0x30080000`), 4 KB, configuration script normally at `0xC00`.

## Unknowns to measure

| Item | Why it matters | How to find |
|---|---|---|
| Test pad pinout | SWD/UART access | Continuity to SoC balls, datasheet ball map |
| Which DDIC this unit uses | Init sequence, refresh mode | Read ID over the bus; match NT37350 / RM69091 / RM69092 |
| Display bus | QSPI vs SPI vs parallel DBI | Probe during boot |
| Touch I2C address/IRQ | CYTTSP5 driver | CYTTSP5 datasheet + bus |
| MAX86170B I2C address/IRQ | HR/SpO2 driver | Datasheet + bus |
| LSM6DSOWTR I2C/SPI address | IMU driver | Datasheet + bus |
| Data partition roles | Resources, FS placement | Dump flash, compare with the NVMS table |
| OTP security bits | Go/no-go | J-Link OTP read |
| Rails and power sequence | Bring-up, battery life | Schematic trace + measurements |
| Haptic driver | Optional | Board trace |

## Test-pad worksheet

Fill this in during Phase 1. Do not guess; measure continuity to known points.

| Pad | Net | Continuity to | Voltage (off) | Voltage (on) | Notes |
|---|---|---|---|---|---|
| TP1 | | | | | |
| TP2 | | | | | |
| TP3 | | | | | |
| TP4 | | | | | |
| TP5 | | | | | |
| TP6 | | | | | |
| TP7 | | | | | |
| TP8 | | | | | |

Known references on a bare DA14697:

- `M33_SWDIO`, `M33_SWCLK`, `RESET`, `GND`, `VBAT`, `VDD`.
- UART TX usually has a pull-up and emits boot messages at 115200 8N1.
- Flash QSPI: `CS`, `CLK`, `D0..D3`; accessible on the flash package.

## Board photos

Store original photos in `experiments/<date>/photos/` and link them here. Do not
commit images that contain personal data or pairing keys.

## Sources

- 52audio teardown: https://www.52audio.com/archives/81334.html
- eWise/sohu teardown: https://www.sohu.com/a/471653946_120062023
- Renesas DA1469x datasheet: https://www.renesas.com/eu/en/document/dst/da1469x-datasheet
- BreakMi paper (protocol/security): https://doi.org/10.46586/tches.v2022.i3.330-366

# Component strings in the official 1.0.6.20 payload — 2026-11-28

## Goal

Find out which display, touch, sensor and flash parts the stock firmware
supports, without opening the band. This is input for the RebbleOS port
([docs/rebbleos-port.md](../../docs/rebbleos-port.md)).

## Method

The verified official image is at `/tmp/opencode/fw/PANGU_L_1.0.6.20.fw`
(MD5 `1514846d0ebf1a71bb4dd7258aa8f383`). The payload starts at file offset
`0x400`; the working copy is `/tmp/opencode/payload.bin`:

```sh
python3 - <<'EOF'
d = open("/tmp/opencode/fw/PANGU_L_1.0.6.20.fw", "rb").read()
open("/tmp/opencode/payload.bin", "wb").write(d[0x400:])
EOF

strings -a -n 5 /tmp/opencode/payload.bin | grep -iE "lcd|panel|cyttsp|lsm6|bmi|icm|max86|w25q|gd25"
```

## Display

A single string block at payload `0x188ee6` lists the LCD/DDIC selection:

```
0x188ee6  [%u] [LCD]id:0x%x,bl:0x%x,mode:0x%x
0x188f0f  [%u] Lcd ID 0x%x IC 0x%x
0x188f2a  [%u] lcd ksvisionox_jxtxd
0x188f46  [%u] lcd ksvisionv_zhanrui
0x188f63  [%u] lcd shtianma_dpte
0x188f7c  [%u] lcd shtianma_whtianma
0x188f99  [%u] lcd boe_jxtxd
0x188fae  [%u] lcd boe_dpte
0x188fc2  [%u] lcd ksvisionox_dpte
0x188fdd  [%u] no lcd
0x188feb  [%u] lcd ic RM69091
0x189001  [%u] lcd ic RM69092
0x189017  [%u] lcd ic NT37350
0x18902d  [%u] no lcd ic
0x18903e  [%u] lcd id test 0x%x
```

So the firmware supports three DDICs (Raydium `RM69091`, `RM69092`; Novatek
`NT37350`) and several panel suppliers (BOE, Tianma, Visionox). The app reads
an ID and picks the driver; a port must either repeat that or hard-code the
part on the target unit.

## Touch

```
CYTTSP5
cyttsp5_presence
cyttsp5_read_default_nosize
cyttsp5_wait_and_check_cmd_id
cyttsp5_wait_power_cmd
cyttsp5_hardware_open
cyttsp5_hardware_close
_ts_i2c_write
_ts_i2c_read
```

The firmware talks to a Cypress/Infineon **CYTTSP5** over I2C. The public
teardown lists a Parade TMA525, which may be a different revision; verify the
marking on the actual unit.

## IMU and PPG

```
LSM6DSO / lsm6dso
BMI260 / bmi260_selftest
[ICM] selftest ...
MAX8617X PPG / SPO2 / WEAR
```

Again multi-source: ST LSM6DSO, Bosch BMI260, or an ICM part. PPG is the Maxim
MAX86170 family.

## Flash

```
[%u] using W25Q256
[%u] using GD25LQ256
```

Both are 32 MB QSPI NOR parts; the board may use either.

## What this does not give

- The panel init sequence, bus type (QSPI/DBI) or reset/power timing.
- The CYTTSP5 I2C address, IRQ pin or report format.
- Which variant this specific band uses.

Those need a disassembly of the display/touch driver functions or a logic
analyzer on a sacrificial unit.

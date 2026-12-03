# Diagnostics and safe bring-up

This is the checklist for the first physical session. It is deliberately
conservative: read first, write last, and never write flash until a RAM-loaded
image has run and a recovery path exists.

> Only work on a device you own. Opening the band voids the warranty and can
> destroy it. Use a sacrificial unit if possible.

## Tools

Minimum:

- J-Link EDU/EDU Mini or Black Magic Probe.
- Fine-tipped multimeter, tweezers, plastic pry tools, suction cup.
- Hot plate or temperature-controlled heat gun (60–80 °C surface).
- USB power meter or bench supply.
- Fine enamelled wire (0.1 mm) and soldering iron with a fine tip.

Recommended:

- USB microscope or macro camera.
- Logic analyzer (8+ channels, 24 MHz+).
- DA1469x dev kit for comparison.

## Phase 0 — before opening

1. Record the band model, firmware version, and current behaviour.
2. Charge to 50–80 %. Do not work on a fully charged or swollen battery.
3. Prepare a clean, ESD-safe bench. Ground yourself.
4. Label a storage box for screws, shield can, and display assembly.
5. Back up the phone's Gadgetbridge database and auth key (your own device only).

## Phase 1 — open and identify

1. Heat the display edge evenly to soften adhesive. Do not exceed ~80 °C.
2. Use a suction cup and plastic pry tool; work slowly around the edge.
3. Disconnect the battery before removing the main board.
4. Photograph both sides of the board at high resolution. Capture every chip
   marking, especially the SoC, flash, sensors, and the display FPC.
5. Confirm the SoC marking. Expected: `DA14697`.
6. Look for the row of test pads on the shield can. Photograph and number them.

Record in `experiments/YYYY-MM-DD/`.

## Phase 2 — map test pads

With the battery disconnected:

1. Find GND by continuity to the battery negative and the shield can.
2. Find VBAT and VDD rails.
3. Probe candidate pads for SWDIO/SWCLK. On DA1469x, `M33_SWDIO` is pulled up and
   `M33_SWCLK` is pulled down internally; a multimeter may show weak pulls.
4. Look for a UART TX pad: it often has a pull-up and emits data during boot.
5. Check continuity between the flash package pins and test pads. The QSPI lines
   are useful even if SWD is locked.
6. Fill the table in [hardware.md](hardware.md#test-pad-worksheet).

Do not solder yet if test hooks fit. If you must solder, use the lowest possible
temperature and short wires.

## Phase 3 — connect the debugger

Primary: J-Link. Use `-device DA14697` if your J-Link software knows it; otherwise
use `Cortex-M33`.

```sh
JLinkExe -device DA14697 -if SWD -speed 4000 -autoconnect 1
```

At the J-Link prompt:

```text
connect
halt
```

Expected: J-Link reports a Cortex-M33 core and a halt. If connection fails:

- try `-speed 1000`;
- try connect under reset (hold RESET low, start J-Link, release);
- check that you are on **M33** SWD, not CMAC SWD;
- check GND and target voltage;
- try `JLinkExe -device Cortex-M33 ...`.

Record the exact IDCODE/ROM table output.

### If SWD connects

Read OTP and flash before anything else. Run from the session's dump directory:

```sh
cd experiments/YYYY-MM-DD/dumps
```

```text
savebin otp.bin, 0x10080000, 0x1000
savebin flash.bin, 0x16000000, 0x2000000
```

`0x2000000` is 32 MB, matching the W25Q256JW. If the dump is shorter or reads
0xFF, stop and check the QSPI mapping/region size.

Compute hashes twice:

```sh
sha256sum otp.bin flash.bin
```

Re-read into a second directory and compare. Store copies outside the repository.

Analyze with the host tool:

```sh
cd ../../../tools
PYTHONPATH=src python3 -m miband6lab flash ../experiments/YYYY-MM-DD/dumps/flash.bin
```

### If SWD is locked

1. Check for UART activity at boot (115200 8N1) on candidate TX pads.
2. If the ROM development mode is enabled, the boot ROM exposes a serial
   bootloader; use the DA1469x booter protocol to read flash. Do not write yet.
3. If both SWD and development mode are disabled, the remaining documented path
   is the DaBootZone boot ROM vulnerability (CVE-2024-25076/25077). That is a
   research project of its own; stop and reassess.

## Phase 4 — OTP interpretation

Use the host tool:

```sh
cd tools
PYTHONPATH=src python3 -m miband6lab otp ../experiments/YYYY-MM-DD/dumps/otp.bin
```

It prints the configuration-script commands and decodes `SECURE_BOOT_REG`. If
the script offset is empty, it scans the whole dump for that register write.

Look for:

- `SECURE_BOOT` bit in `SECURE_BOOT_REG`;
- `FORCE_DEBUGGER_OFF` sticky bit;
- development-mode disable command `0x70000000`;
- UART STX timeout;
- product header address.

Decision tree:

| SWD | Dev mode | Secure Boot | Meaning |
|---|---|---|---|
| yes | any | off | Best case: full custom firmware path |
| yes | any | on | RAM experiments possible; flash boot needs a bypass |
| no | yes | any | Serial bootloader path; read/write possible |
| no | no | on | DaBootZone-class work or stop |

## Phase 5 — RAM boot, no flash write

Only after the dump is backed up:

1. Build a minimal Zephyr image for `da14697` (see `firmware/`).
2. Load it into SRAM with J-Link (`loadbin` to a free SRAM address, set PC, run).
3. Confirm execution with a GPIO toggle or UART message on a known pad.
4. Power-cycle and confirm the stock firmware still boots.

If RAM boot works, the toolchain, clock init, and SRAM map are validated. Only
then plan a flash write.

## Phase 6 — first flash write (later)

Prerequisites:

- known-good dump and OTP backup;
- recovery procedure tested on the dev kit;
- image wrapped with the correct DA1469x product/image header;
- a way to re-enter the boot ROM or SWD after a bad write.

Write to the **inactive** image slot first, never over the running image.

## Stop conditions

Stop immediately if:

- the battery swells, heats, or smells;
- the board draws more than expected current;
- the debugger reports a locked/secure device and you do not have a written plan;
- you cannot restore the original dump.

## Log template

Use [../experiments/log-template.md](../experiments/log-template.md) for every
session.

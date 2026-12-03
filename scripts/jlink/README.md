# J-Link and GDB notes

Everything here is **read-only** until the OTP and flash dumps are backed up and
the RAM image has run. The scripts do not contain an erase or write command.

## 1. Identify the debug port

Find `M33_SWDIO` and `M33_SWCLK`. The CMAC (BLE controller) has its own SWD pair;
connecting to it will not give access to the application core. If the board has
a 10-pin J-Link footprint, pin 1 is VTref, 3/5 are SWDIO/SWCLK, 4/6/8/10 are GND.

Check the target voltage before connecting. J-Link does not power the band.

## 2. Connect

```sh
JLinkExe -device DA14697 -if SWD -speed 4000 -autoconnect 1 \
         -CommanderScript scripts/jlink/connect.jlink
```

If the core does not halt, try `-speed 1000`, then connect under reset:
hold RESET low, start J-Link, release RESET after `connect`.

Record the exact J-Link output (IDCODE, ROM table, errors) in the experiment log.

## 3. Dump

```sh
mkdir -p experiments/YYYY-MM-DD/dumps
cd experiments/YYYY-MM-DD/dumps
JLinkExe -device DA14697 -if SWD -speed 4000 -autoconnect 1 \
         -CommanderScript ../../../scripts/jlink/dump.jlink
sha256sum otp.bin flash.bin
```

Repeat the dump into a second directory and compare hashes:

```sh
cmp otp.bin ../dumps-second/otp.bin
cmp flash.bin ../dumps-second/flash.bin
```

Then inspect without a device:

```sh
cd ../../../tools
PYTHONPATH=src python3 -m miband6lab otp ../experiments/YYYY-MM-DD/dumps/otp.bin
PYTHONPATH=src python3 -m miband6lab flash ../experiments/YYYY-MM-DD/dumps/flash.bin
```

## 4. RAM boot

Build the SRAM variant:

```sh
MODE=ram ./scripts/build-firmware.sh
```

Start the GDB server and load:

```sh
JLinkGDBServer -device DA14697 -if SWD -speed 4000
# second terminal
arm-zephyr-eabi-gdb build/miband6-ram/zephyr/zephyr.elf
(gdb) source scripts/jlink/ramboot.gdb
```

If the banner does not appear, check:

- the UART pad and baud rate (115200 8N1);
- that the image is really linked at `0x20000000` (`CONFIG_XIP=n`);
- that the reset halted the core before `load`;
- that `$pc` points into the loaded image, not into flash.

Power-cycle the band afterwards and confirm that the stock firmware still boots.
If it does not, stop and restore from the verified dump.

## 5. What not to do

- Do not run `erase`, `loadbin` to `0x16000000`, or any flash write.
- Do not change OTP bits. OTP writes are permanent.
- Do not connect the debugger while the battery is charging unless the setup is
  known to share ground safely.

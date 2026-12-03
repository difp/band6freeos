# DA1469x image format (`Pp` / `Qq`)

The Mi Band 6 flash starts with a product header (`Pp`). Application images are
`Qq` containers. Huami's `.fw` file is exactly a `Qq` image plus an
`HMFWSIGN` trailer; the DFU updater writes that file into the firmware
partition.

The host tools build this format. The layout below was cross-checked against
Renesas `ezFlashCLI` 1.0.29 (`ezFlashCLI/ezFlash/smartbond/smartbondDevices.py`,
`da1469x.make_image_header` / `make_product_header`), which is the vendor tool
Zephyr's `ezflashcli` runner invokes.

## `Qq` image

| Offset | Size | Value |
|---|---|---|
| `0x00` | 2 | `"Qq"` |
| `0x02` | 4 | payload size, u32 LE |
| `0x06` | 4 | payload CRC32, u32 LE |
| `0x0A` | 16 | version string, zero padded |
| `0x1A` | 4 | timestamp, u32 LE (ezFlashCLI writes 0) |
| `0x1E` | 4 | IVT offset, u32 LE (`0x400`) |
| `0x22` | 4 | section `0xAA22`, length 0 |
| `0x26` | 4 | section `0xAA44`, length 0 |
| `0x2A` | — | `0xFF` padding up to `0x400` |
| `0x400` | n | payload (the application binary) |

The CRC32 covers the payload only, starting at the IVT offset. The band's
image writer additionally rejects an image when `size + IVT offset` exceeds
`0x2FE000` (literal at payload `0x540a8` in firmware `1.0.6.20`);
`miband6lab dfu inspect` and `dfu flash` enforce the same limit.

Rebuilding the header from the official `1.0.6.20` payload (same version and
timestamp) reproduces the vendor bytes exactly:

```
official: 51 71 e4 11 23 00 46 aa 2b 5d 31 2e 30 2e 30 2e 31 ...
built:    51 71 e4 11 23 00 46 aa 2b 5d 31 2e 30 2e 30 2e 31 ...
```

`miband6lab dfu build` reproduces this header; `dfu inspect` and
`miband6lab fw` re-check the CRC. Example with the diagnostic Zephyr build:

```sh
cd tools
PYTHONPATH=src python3 -m miband6lab dfu build \
    /tmp/miband6-build/miband6-xip/zephyr/zephyr.bin \
    -o zephyr-diagnostic.fw --version 0.1.0.0
```

or `WRAP=1 ./scripts/build-firmware.sh`, which writes `zephyr.fw` next to the
binary.

Result with the pinned toolchain (2026-11-29): 47,540 bytes, payload 46,516
bytes, CRC32 `0xa110f724`, no `HMFWSIGN` trailer (as expected for a non-Huami
image).

## `Pp` product header

| Offset | Size | Value |
|---|---|---|
| `0x00` | 2 | `"Pp"` |
| `0x02` | 4 | active image address, u32 LE |
| `0x06` | 4 | update image address, u32 LE |
| `0x0A` | 4 | `FLASH_BURSTCMDA_REG` value |
| `0x0E` | 4 | `FLASH_BURSTCMDB_REG` value |
| `0x12` | 2 | `0xAA11`, big-endian |
| `0x14` | 2 | config command length, u16 LE |
| `0x16` | n | config command bytes |
| — | 2 | CRC16/XMODEM (init `0xFFFF`) over everything above |
| — | — | `0xFF` padding to `0x1000` |

The header is written twice: at `0x0` and at `0x1000` (backup).

`miband6lab dfu product-header` builds it with the vendor flash parameters:

```sh
PYTHONPATH=src python3 -m miband6lab dfu product-header \
    -o pp.bin --active 0x10000
```

The default profile is the Mi Band 6 `W25Q256JW` from Renesas
`flash_database.json` (`BURSTCMDA=0xA8A500EB`, `BURSTCMDB=0x00000066`,
write-config `31 02 07`). The 4096-byte result is byte-identical to
`ezFlashCLI`'s `make_product_header` for the same inputs (SHA-256
`6cd7856c…c15509cb74`), CRC `0xBAA5`.

To reproduce what the Huami updater does with an existing header (read it,
replace the update address, keep the flash config, recompute CRC):

```sh
PYTHONPATH=src python3 -m miband6lab dfu product-header \
    --from pp.bin --update 0x300000 -o pp-patched.bin
```

The burst registers and the flash config command describe the actual QSPI part
(`W25Q256JW` on the Mi Band 6) and must come from a real flash dump or from
`ezFlashCLI image_flash`. Do not invent them: a wrong product header can stop
the ROM from booting even with a correct image.

## What is still unknown

- **Where the Huami updater writes the image.** Resolved statically: the
  flash has two firmware slots, `0x2000` and `0x400000`, `0x2FE000` bytes
  each. The updater reads the active address from the product header,
  chooses the *other* slot, writes the image there, and stores that slot's
  offset at header `+6`. The table and the instruction trace are in
  [flash-layout.md](flash-layout.md). The base-0 build is still the right
  first custom image because the slot is chosen at runtime.

- **Base-0 versus XIP.** The official firmware is linked at **0**, not at the
  QSPI window: its data literals are image-relative (for example, the literal
  at payload `0x53fc4` is `0x195c85`, a string inside the same payload), and
  the datasheet says the booter copies the IVT to RAM and remaps address zero
  to QSPI flash (`6.7.5 Load Image`). This is why Huami's image does not care
  about the partition offset.
  Zephyr's default XIP build links at `0x16000000 + offset + 0x400`, so it
  only runs if the container is at the exact address it was built for. The
  `MODE=zero` build links at 0 and matches the Huami model:

  ```sh
  MODE=zero WRAP=1 ./scripts/build-firmware.sh
  ```

  It produces the same 47,540-byte container as the XIP build, with a base-0
  payload (`zephyr.elf` entry `0x2245`, `z_arm_reset` at `0x2244`,
  `rom_start` at `0x0`; payload CRC32 `0xa110f724`). This is the candidate
  for a Huami DFU test. It is still
  unproven: the IVT table format and the remap behaviour with a custom image
  need a dev kit or the band itself. Secure Boot is not a concern for the
  shipped image: its `Qq` security section is empty, so the ROM's Ed25519
  check is not in force (datasheet 6.7.4, 6.11.2).
- **Whether the existing product header is preserved by the Huami `upgrade`
  command.** Resolved: the write callback `0x53ec4` reads the existing header
  from `NVMS_PRODUCT_HEADER_PART`, replaces only the update address at `+6`,
  keeps the active address and flash configuration, recomputes the CRC16 and
  writes both copies. It does not validate the image signature. See
  [flash-layout.md](flash-layout.md).
- **Flash profile.** `dfu product-header` uses the vendor values for
  `W25Q256JW` (from `ezFlashCLI`'s database) and reproduces the vendor header
  byte for byte. It is only needed for an SWD/dev-kit write; the Huami DFU
  path updates the header itself.

## Boot-contract check

Before an image may be flashed, `dfu check-boot` verifies the parts the ROM
depends on:

```sh
PYTHONPATH=src python3 -m miband6lab dfu check-boot zephyr.fw
```

- `Qq` header parses, payload fits the file, CRC32 matches;
- `ivt_offset + payload_size <= 0x2FE000` (one firmware slot);
- word 0 is an 8-byte-aligned stack pointer inside SRAM
  (`0x20000000`..`0x20080000`);
- word 1 is a Thumb reset handler inside the payload (base-0) or inside the
  QSPI window `0x16000000`.. (XIP);
- the first 16 vectors are zero or Thumb addresses.

The same check runs automatically after `WRAP=1`, and a failure stops the
build. It is calibrated against the official image: `1.0.6.20` reports
`model: base-0`, stack `0x20034578`, entry `0x32d`, `boot contract: PASS`.

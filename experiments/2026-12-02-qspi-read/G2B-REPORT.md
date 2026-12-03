# G2b report — fail-safe stage-1 image rewritten into slot A

Date: 2026-12-02. Band `FF:F2:93:A3:A5:A3`, `V1.0.6.20`, MTU 23,
persisted `0x0032` token (`--no-auth`). This is a repeat of G2 with the
post-fail-safe build; it replaces the 49 520-byte read-only image that G2
had left in slot A.

## What was written

`experiments/2026-12-02-stage1-image/stage1-readonly-failsafe.fw`

| Field | Value |
|---|---|
| size | 49 552 bytes |
| container | `Qq`, payload 48 528 bytes, IVT offset `0x400` |
| payload CRC32 | `0xC7ABED2A` (matches the `Qq` header) |
| entry | `0x26AD` |
| sha256 of `.fw` | `d54617a496aeaed5a508a44b273b2862e455d4a0bab0ef3ae093e779adea925b` |
| destination | slot A, `0x002000..0x00E190` (13 sectors) |

The image includes the fixed `stage1_boot_decide()` (no jump into custom
unless the attempt counter write is confirmed) and
`stage1_cmac_source_check()`. It is still **read-only**: `main()` never
arms the write HAL.

`Pp` still reads `active = update = 0x400000` (slot B), so the ROM boots
the stock image, not slot A. Nothing outside `0x2000..0xE190` was erased
or programmed.

## Method

Same `bulk_shell.S` gate as G2, with the hard-coded window widened by 32
bytes (`0x2000..0xE190`, `IMG_SIZE = 49552`):

| Request | Meaning |
|---|---|
| `M6B` + offset u32 + pad(2) | arm; cursor = `0x2000 + offset` (offset % 8 == 0) |
| `M6E` + pad(6) | erase the 4 KiB sector at the cursor |
| `W` + 8 data bytes | program 8 bytes, advance the cursor |
| `M6D` + addr u32 + len u16 | alias read for verification |
| `M6S` + pad(6) | disarm and restore the real vtable |

Erase and program are the audited stock updater wrappers `0xd1a22` /
`0xd19f0`, not the unproven own QSPI HAL. Per sector: arm → erase → read
back 4 KiB and require all `FF` → program 8-byte blocks → read back and
compare. A mismatch is retried up to three times; then the run aborts.

Artifacts for this run use the `b` tag so the original G2 evidence stays
intact: `g2-b-slotA-before.bin`, `g2-b-slotA-after-49552.bin`,
`g2-b-write-report.md` / `.json`.

## Pre-flight (offline)

- `build_shells.sh` / `test_shells.py`: 60 checks PASS. The boundary tests
  now cover the last 8 bytes at `0xE188`, cursor `0xE190`, and an arm
  request at offset `0xC190` being rejected.
- `test_g2_sim.py`: drives `bulk_shell.bin` under Unicorn with the exact
  6 194-request sequence; the modelled slot A matches the `.fw` byte for
  byte and the real vtable is restored.
- `g0_offline_test.py`: PASS.

## Pre-flight (live, read-only)

- `bulk_shell` installed through the proven overflow; backup of the region
  that G2b would overwrite: `g2-b-slotA-before.bin`, 49 552 bytes, sha256
  `d2dac9369d3b74a711a26eeb2bc94ba1010c8c460750046a7abc8a498e0356c1`.
- The live backup equals `g2-slotA-after-49520.bin` (the G2 read-back)
  followed by 32 bytes of `FF`, i.e. exactly what G2 left behind.

## Result — 13/13 sectors PASS

Every sector erased to `FF`, was programmed in 8-byte blocks and read back
exactly. The final full read-back equals the `.fw`:

```
sha256=d54617a496aeaed5a508a44b273b2862e455d4a0bab0ef3ae093e779adea925b
```

The real vtable was restored (`02 01`). 16 write-stage checks PASS
(install, 13 sectors, full read-back, vtable restore).

## Post-flight G0 — 17/17 PASS

- `Pp` @`0x0` and @`0x1000` match the reference; CRC16 `0xE9AD`,
  `active = update = 0x400000`, `burstA = 0xA82000EB`, `burstB = 0x66`,
  config `31 02 07`.
- Slot A holds a `Qq` image and its first 16 KiB match the fail-safe
  image.
- Slot B head matches the reference, `Qq`, device CRC32 `0x60A76F66`.
- Slot B tail anchors and the `PANGU_L_59.res` slice are unchanged.

## What this does not prove

- The image is still read-only; its own `qspi_hal.c` and RAM exception
  stub are validated only on the model/Unicorn. It must not be booted
  until a dev kit or sacrificial band validates the driver.
- QSPIC timing is still unmeasured, and a power loss in the middle of an
  erase/program is not modelled.
- G3 (`Pp.update = A`) and G4 (`Pp.active = A`) were not attempted. They
  need a bootable image, a proven write driver and a confirmed CMAC copy.

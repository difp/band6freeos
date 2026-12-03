# G2c report — chainloader stage-1 written into the inactive slot A

Date: 2026-12-03. Band `FF:F2:93:A3:A5:A3`, `V1.0.6.20`, battery 100 %,
MTU 23, persisted `0x0032` token (`--no-auth`). This continues G2b: the
read-only fail-safe image in slot A is replaced by the chainloader
stage-1. **`Pp` was not written, nothing was rebooted, and the image has
not been booted.**

## What was written

`experiments/2026-12-02-stage1-chainload/stage1-boot.fw`

| Field | Value |
|---|---|
| size | 52 752 bytes |
| container | `Qq`, payload 51 728 bytes, IVT offset `0x400` |
| entry | from the `Qq` payload |
| sha256 of `.fw` | `22691960bb79db87c16fc9ddd90ae270642fa60de392086b1198a05fe76e09a1` |
| destination | slot A, `0x002000..0x00EE10` (13 sectors) |

This is **only the stage-1 chainloader**. The OS at `custom + 0x20000`
(`0x022000`) and the two boot-counter sectors (`0x2FE000`, `0x2FF000`) were
not written. Slot A is therefore not yet a complete bootable slot — on
purpose, so it cannot run a half-installed OS by accident.

## Pre-flight

- Read-only G0: **17/17 PASS**. `Pp` = `active = update = 0x400000`,
  CRC16 `0xE9AD`, slot B CRC-32 `0x60A76F66`, vtable `02 01`.
- Slot A held `stage1-readonly-failsafe.fw` (49 552 bytes). Backup of the
  whole 52 752-byte overwrite window: `slot-boot-slotA-before.bin`,
  sha256 `1e3dda255523dadda6dbf33853ea674985928cb1a88f04c79b58597604bfd2e3`.
  It equals the fail-safe image followed by 1 200 bytes of `FF`.
- New shell: the proven `bulk_shell.S` assembled with
  `--defsym IMG_SIZE=52752` into `bulk_shell_boot.bin`. The default
  49 552-byte build is byte-identical to the old `bulk_shell.bin`
  (sha256 `88be5c75…`), so the G2 path is unchanged.
- Offline: `test_bulk_boot.py` writes the whole 52 752-byte image into the
  modelled slot A, checks the exact end `0xEE10`, rejects the arm/write
  past the end, and proves `Pp`, slot B and the vtable are untouched.
  `test_shells.py`, `test_qspi_probe_shell.py`, `test_g2_sim.py` and
  `g0_offline_test.py` still PASS.
- Live selftest (read-only): the boot shell installs, a no-reply `M6B`
  keeps the link alive, slot A head reads back `Qq 90 bd …`.

## Method

Same gate and stock wrappers as G2/G2b: `M6B` arm + `M6E` erase +
`W` 8 bytes + `M6D` alias read, using the audited stock updater routines
`0xd1a22` / `0xd19f0`. Per sector: arm → erase → require `FF` → program
8-byte blocks → read back and compare. A mismatch is retried three times,
then the run aborts. The hard-coded shell window ends exactly at the image
(`0xEE10`); no other address can be armed, erased or programmed.

## Result — 13/13 sectors PASS

Every sector erased to `FF`, was programmed and read back exactly. Final
full read-back equals the `.fw`:

```
sha256=22691960bb79db87c16fc9ddd90ae270642fa60de392086b1198a05fe76e09a1
```

Write stage: **21 checks, 0 failures** (`slot-boot-write-report.md`).
Independent read-only re-verification: **8 checks, 0 failures**
(`slot-boot-verify-report.md`):

- slot A matches the `.fw` byte for byte;
- `Pp` region still matches the pre-write reference, both copies CRC16
  `0xE9AD`, `active = update = 0x400000`;
- slot B head matches the reference and is still `Qq`;
- real vtable restored (`02 01`).

Post-flight G0: **17/17 PASS**, including the device-side stock CRC-32
`0x60A76F66` and the slot-B tail anchors. The band reconnects and
reports battery 100 %.

## Rollback

The write is reversible without touching the boot path:

- `Pp` still points at the untouched stock slot B, so the ROM boots the
  stock `V1.0.6.20` on every reset;
- slot A can be rewritten from `slot-boot-slotA-before.bin` (or simply
  left as is, or filled with `FF`) using the same proven shell;
- no product header, counter sector or stock sector was changed.

## What this does not prove / why it stopped here

- The stage-1's own clean-room QSPI HAL and the RAM exception stub have
  not run on the band. The image is in slot A but **must not be booted**
  until that path is validated.
- The OS image at `0x022000` and the counter sectors are absent, so the
  slot is not bootable as a whole.
- G3 (`Pp.update = 0x2000`) was **not** attempted. It is not a safe
  rollback point: the project's reading of the DA1469x booter is that it
  enters the upgrade slot when `active != update` (see
  `docs/install-path-answer.md`), so the next reset could enter the
  unproven stage-1 instead of the stock image. That has not been proven
  live, and a failed stage-1 could leave no BLE path back without opening
  the band. G4 remains closed.

# G2 report — stage-1 image written to slot A

Date: 2026-12-02. Band `FF:F2:93:A3:A5:A3`, `V1.0.6.20`, MTU 23,
persisted `0x0032` token (`--no-auth`).

## What was written

`experiments/2026-12-02-stage1-image/stage1-readonly.fw`

| Field | Value |
|---|---|
| size | 49 520 bytes |
| container | `Qq`, payload 48 496 bytes, IVT offset `0x400` |
| payload CRC32 | `0xA1444846` (matches the `Qq` header) |
| sha256 of `.fw` | `67ec7dc61200944276e09e319bc2cc973d9c8e3aa5b355b5fd804d1050fd5c0c` |
| destination | slot A, `0x002000..0x00E170` (13 sectors) |

`Pp` still reads `active = update = 0x400000` (slot B), so the ROM boots
the stock image, not slot A. Nothing outside `0x2000..0xE170` was erased
or programmed.

## Method

The 2021 dispatcher hands the fake gate only the first 9-byte frame, so a
multi-frame request is useless. `bulk_shell.S` (594 bytes) keeps a cursor
in SRAM and accepts one request at a time:

| Request | Meaning |
|---|---|
| `M6B` + offset u32 + pad(2) | arm; cursor = `0x2000 + offset` (offset % 8 == 0) |
| `M6E` + pad(6) | erase the 4 KiB sector at the cursor |
| `W` + 8 data bytes | program 8 bytes, advance the cursor |
| `M6D` + addr u32 + len u16 | alias read for verification |
| `M6S` + pad(6) | disarm and restore the real vtable |

The window is hard-coded: `0x2000..0xE170`; erase requires a 4 KiB-aligned
cursor inside the window; a write past `0xE170` is rejected. Erase and
program are the **stock updater wrappers** `0xd1a22` / `0xd19f0`, already
audited in G1, not the unproven own QSPI HAL.

Per sector: `M6B` → `M6E` → read back 4 KiB and require all `FF` →
512 blocks of 8 bytes (`W`) → read back the whole sector and compare.
A mismatch is retried up to three times (erase + rewrite), then the run
aborts. The whole image is read back at the end.

## Pre-flight (offline)

- `build_shells.sh` / `test_shells.py`: 60 checks PASS (audit, write,
  probe and bulk shells; parsing, arguments, stack balance, address
  interlocks, no-reply returns, restore).
- `test_g2_sim.py`: drives `bulk_shell.bin` under Unicorn with the exact
  6 190-request sequence over a 4 MiB aliased-flash model; the modelled
  slot A matches the `.fw` byte for byte. The real vtable is restored.

## Pre-flight (live, read-only)

- `bulk_shell` installed through the proven overflow; slot A head read
  (`4e091000…`, the old `NERES;` staging).
- `M6B` (a handled request that sends no reply) followed by `M6D`: the
  link survived, so the no-reply return path is safe.
- Backup of the region that G2 would overwrite: `g2-slotA-before.bin`,
  49 520 bytes, sha256
  `17c45bce531a262bfe74407caa4290f268182707433867c701e2230b2fc6ec8f`.
  `--stage write` refuses to run without this file.

## Result — 13/13 sectors PASS

Every sector erased to `FF`, was programmed in 8-byte blocks and read back
exactly. The final full read-back equals the `.fw`:

```
sha256=67ec7dc61200944276e09e319bc2cc973d9c8e3aa5b355b5fd804d1050fd5c0c
```

The real vtable was restored (`02 01`).

## Post-flight G0 — 17/17 PASS

- `Pp` @`0x0` and @`0x1000` match the reference; CRC16 `0xE9AD`,
  `active = update = 0x400000`, `burstA = 0xA82000EB`, `burstB = 0x66`,
  config `31 02 07`.
- Slot A holds a `Qq` image and its first 16 KiB match the stage-1 image.
- Slot B head matches the reference, `Qq`, device CRC32 `0x60A76F66`.
- Slot B tail anchors and the `PANGU_L_59.res` slice are unchanged.

## Artifacts

| File | Contents |
|---|---|
| `bulk_shell.S` / `bulk_shell.bin` | the 8-byte write gate (594 bytes) |
| `g2_write.py` | stages `plan` / `selftest` / `backup` / `write` |
| `test_g2_sim.py` | offline full-sequence simulation |
| `g2-slotA-before.bin` | backup of the overwritten region |
| `g2-slotA-after-49520.bin` | live read-back, equals the `.fw` |
| `g2-write-report.md` / `.json` | machine-written check log |
| `g2-backup-report.md`, `g2-selftest-report.md` | earlier stages |

## What this does not prove

- The image is **read-only**; its own `qspi_hal.c` and RAM exception stub
  are validated only on the model/Unicorn. It must not be booted until a
  dev kit or sacrificial band validates the driver.
- Slot A held the 49 520-byte G2 build until G2b (same day) rewrote it
  with `stage1-readonly-failsafe.fw` (49 552 bytes), which includes the
  fixed `stage1_boot_decide()` and the CMAC-source check. See
  [G2B-REPORT.md](G2B-REPORT.md).
- QSPIC timing is still unmeasured, and a power loss in the middle of an
  erase/program is not modelled.
- G3 (`Pp.update = A`) and G4 (`Pp.active = A`) were not attempted. They
  need a bootable image, a proven write driver and a confirmed CMAC copy.

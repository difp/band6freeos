# Flash layout: two firmware slots and where an update lands

This note records the NVMS partition map recovered from the official
`1.0.6.20` payload. It closes the last "we do not know where the updater
writes" question and explains why the base-0 build is the right first custom
image.

Everything here is static analysis of the shipped firmware plus the DA1469x
datasheet. Nothing has been written to a band.

## The table

The NVMS partition table sits at payload `0x217ad8` and has 14 entries of
6 bytes:

```
u16 start_sector
u16 size_sectors     (0 = up to the next entry)
u8  id
u8  flags
```

`nvms_init` (`0xe79f8`) copies it into a linked list at `0x20007a94`;
`ad_nvms_open(id)` (`0xe7aa0`) walks that list. The unit is a 4 KB sector:
the entries are contiguous, and the last one ends exactly at 32 MiB, the size
of the `W25Q256JW`.

`miband6lab nvms` prints the same table:

```
  id    start       end         size        flags  role
  0x13  0x00000000  0x00002000  0x00002000  0x00   product header
  0x11  0x00002000  0x00300000  0x002fe000  0x00   firmware slot A
  0x0a  0x00300000  0x00400000  0x00100000  0x00   -
  0x12  0x00400000  0x006fe000  0x002fe000  0x00   firmware slot B
  0x0f  0x006fe000  0x006ff000  0x00001000  0x01   -
  0x05  0x006ff000  0x00700000  0x00001000  0x00   -
  0x0c  0x00700000  0x00800000  0x00100000  0x00   -
  0x09  0x00800000  0x00b9a000  0x0039a000  0x00   -
  0x07  0x00b9a000  0x0139a000  0x00800000  0x00   -
  0x08  0x0139a000  0x01c5b000  0x008c1000  0x00   -
  0x0d  0x01c5b000  0x01d5b000  0x00100000  0x00   -
  0x04  0x01d5b000  0x01e5b000  0x00100000  0x00   -
  0x06  0x01e5b000  0x01fff000  0x001a4000  0x00   -
  0x02  0x01fff000  0x02000000  0x00001000  0x00   -
```

Only four ids have a confirmed role:

| id | role |
|---|---|
| `0x13` | product header, `0x0`-`0x2000`; the two `Pp` copies live at `0x0` and `0x1000` |
| `0x11` | firmware slot A, `0x2000`, `0x2FE000` bytes |
| `0x12` | firmware slot B, `0x400000`, `0x2FE000` bytes |
| `0x08` | resource partition, `0x139A000`, `0x8C1000` bytes; the `type 0x82` decompressor writes here |

The other ids are preserved by the parser but are deliberately unnamed: a
flash dump is needed to label them. The map is from `1.0.6.20`; re-check the
two firmware slots before trusting it on a different firmware version.

### Live state of this band (read-only dump, 2026-12-02)

Read through the `0x0032` RAM hook into the uncached QSPI alias
`0x36000000` (no flash write; see
[`../experiments/2026-12-02-qspi-read/`](../experiments/2026-12-02-qspi-read/README.md)
and AUDIT §AD):

```
Pp @ 0x0 and 0x1000: active = update = 0x400000, CRC16 0xE9AD
  burstcmda = 0xA82000EB   burstcmdb = 0x00000066
  config    = 31 02 07 (length 3)
slot B (0x400000): Qq, size 0x231644, CRC32 0x60A76F66 == official .fw
slot B tail:       0x9BC FF, then .res[0x232000:0x2B8CC6] (stale staging),
                   then FF to 0x6FE000; no CMAC blob (it is inside Qq)
slot A (0x2000):   after G2c (2026-12-03) the chainloader stage-1
                   stage1-boot.fw, 52752 B, payload 51728 B,
                   sha256 22691960bb79db87c16fc9ddd90ae270642fa60de392086b1198a05fe76e09a1
                   (G2b had the 49552 B read-only fail-safe image;
                   before G2 this was .res container header + "NERES;")

stage-1-boot layout (stage-1 written in G2c; OS and counters NOT written):
  A+0x00000..0x0EE10  stage-1 chainloader (52 752 B Qq image)  [written]
  A+0x20000..tail-8K  OS image (Qq, payload +0x400, alias 0x16022400) [not written]
  A+0x2FE000/0x2FF000 A/B boot counter (last two 4 KiB sectors) [not written]
```

So on this unit **slot B is the stock slot** and slot A is the inactive
one. `Pp` must be patched, not rebuilt: the live burst/config bytes differ
from the vendor profile (`0xA8A500EB`). Slot A now holds the G2c
chainloader stage-1 image, but only its first 52 752 bytes: the OS at
`A+0x20000` and the counter sectors are absent, and its own QSPI HAL is
validated only on the model/Unicorn. `Pp.active` must not be moved there
until a complete bootable image with a proven driver exists, and never
before the CMAC backup.

Two independent checks confirm the sector unit:

- entry `0x13` is two "sectors" and covers exactly the 8 KB occupied by the
  two product-header copies;
- both firmware slots are `0x2FE000` bytes, the same limit the updater
  enforces (`size + IVT offset <= 0x2FE000`, literal at payload `0x540a8`).

The 1 MB partition between the slots is `0x0a` at `0x300000`; the slots are
not adjacent.

## Where an update is written

`dfu` start-up calls `0x5512c`. That function:

1. opens `0x13` and reads the active image address from product-header
   `+2`;
2. opens both `0x11` and `0x12` and gets their QSPI pointers;
3. compares `active + 0x36000000` with each pointer;
4. returns the partition that does **not** match.

The decisive part of the trace (Thumb, payload addresses):

```
0x55180  movs r0, #0x11 ; bl ad_nvms_open   -> r5 = slot A
0x55196  movs r0, #0x12 ; bl ad_nvms_open   -> r4 = slot B
0x551ac  ldr  r3, [sp, #0x14]               ; active address (+2)
0x551b0  add.w r3, r3, #0x36000000
0x551b4  cmp  r2, r3 ; beq 0x551c0          ; A active -> return r4 (B)
0x551ba  cmp  r2, r3 ; beq 0x551c6          ; B active -> return r5 (A)
```

If the active address matches neither slot, the function returns `NULL` and
the start command fails; the product header must name one of the two slots.

So the updater always writes the new image to the **inactive** slot. The
start handler stores that partition in a global (`0x2005bc5c`) and the write
callback `0x53ec4` reads it back. During the transfer the running image is
not erased, and a power loss only leaves a partial image in the spare slot.
The dangerous step is the product header rewrite at the end.

`type 0x82` is different: it opens the inactive slot only as a **temp file**
(`begin` → `0x5512c`, "open temp file failed"), and its `finish` writes the
decompressed output to partition `0x08` at `0x139A000`, not back to the slot.
After a `0x82` transfer the inactive slot therefore still contains the
staging stream, which is not a bootable `Qq` image. This is the destination
recovered from `0x545b8` (`r3 = *0x2007ad60`) and the `0x113d8` initialiser
that opens id `8` ("open res part failed").

The write callback `0x53ec4` then:

1. opens `0x13`;
2. gets the flash offset of the inactive slot chosen at start-up;
3. reads the flash-config length at `+0x14`, then the full header
   (`0x18 + length` bytes);
4. stores that slot's offset at `header + 6` (the *update* address);
5. recomputes the CRC16 and writes both copies (`0x1000`, then `0x0`).

The active address, the flash configuration and the burst registers are
preserved. This is the same operation `dfu product-header --from` models.

## What happens on the next boot

Per the datasheet (6.7.4):

- if the active and update addresses differ, an upgrade image is available;
- if Secure Boot is enabled, that image is authenticated before use;
- otherwise the booter proceeds to load the image.

The exact commit step is not spelled out in the datasheet: it is not stated
whether the ROM boots the update slot directly, copies it over the active
slot, or leaves the header for the application to commit. That does not
change the first test, but it matters for a **second** update:

- if something commits `active = update`, the next update writes the other
  slot, as intended;
- if nothing commits it, the next update would still regard the old slot as
  active and overwrite the currently running image.

This is why the first live tests should use complete Huami images: the
official `1.0.6.20` and then a version-patched `1.0.6.21`. They contain
whatever commit logic the vendor ships. A Zephyr image is the last step, on
a sacrificial band.

## Consequences for custom images

- **Base-0 is still the correct choice.** The updater chooses the slot at
  runtime, so a XIP image linked for `0x2000` will not run if the updater
  picks `0x400000`. The official image is linked at 0, and the booter remaps
  address zero to the active image; a base-0 image does not depend on the
  slot.
- A slot-specific XIP image is possible, but it needs two builds and a way
  to know the current active slot before sending. That information is in the
  product header, which was read on 2026-12-02 through the read-only RAM
  hook (active = slot B, `0x400000`; see the live-state section above).
- `dfu product-header` is only needed for an SWD/dev-kit write. Over BLE the
  updater patches the real header itself.
- The updater still accepts only a valid `Qq` container: `0x54020` checks
  the `Qq` magic and `size + IVT offset <= 0x2FE000` before writing.

## Risk

The A/B layout protects the transfer, not the commit. If the new image is
structurally valid enough to be written but does not boot, the band can end
up in a reset loop. The datasheet documents signature validation in secure
mode; it does not document a CRC check or an automatic fallback to the old
slot. Treat a bad custom image as a brick until a recovery path is proven.

The first live test was the official `1.0.6.20` through `D5 → D6`
(`validate` → `upgrade`). It exercised the slot selection and product-header
write while changing nothing; it succeeded on 2026-11-28. `D5` is mandatory:
the band verifies the image signature there and only then allows `D6`.

## Partition 2 records

Partition `0x02` (`0x1FFF000`, one 4 KB sector) is the `"ble_platform"`
record area, not a scanned config store. `0xe864c` opens it and installs a
static map; `0xdf3fc` uses that map to supply the CMAC calibration records.

```
0x217bdc  { char *name = 0x2176d4 "ble_platform"; u32 id = 2; ...;
            entry *map = 0x217b94; u32 count = 9; }
0x217b94  9 x { u8 id; u8 flags; u16 len; u32 offset }
```

| id | len | offset | role |
|---|---|---|---|
| `0x01` | 7 | `0x00` | service |
| `0x07` | 3 | `0x07` | calibration, 2 bytes + flag |
| `0x11` | 2 | `0x13` | BLE flag, 1 byte + flag |
| `0x40` | 3 | `0x17` | calibration, 2 bytes + flag |
| `0x41` | 2 | `0x1A` | calibration, 1 byte + flag |
| `0x42` | 2 | `0x1C` | calibration, 1 byte + flag |
| `0x43` | 3 | `0x1E` | calibration, 2 bytes + flag |
| `0x44` | 3 | `0x21` | calibration, 2 bytes + flag |
| `0x80` | 17 | `0x24` | service |

`len` includes the trailing commit flag; `0xdf3fc` requires
`record_len == len + 1` (data length + flag) and a zero flag byte. The MIT
reader is `experiments/2026-12-03-nvms/nvms_record.c`.

A read-only dump on 2026-12-03 confirmed the map: record `0x01` at offset 0
is the band's BLE MAC (`FF:F2:93:A3:A5:A3`, little-endian) plus a zero flag.
On that unit records `0x07`, `0x11` and `0x40..0x44` are erased (`0xFF`), so
the stock CMAC keeps its `0x32`/image defaults and publishes no `0x11`
flag. A different unit may have them committed.

## Reproduce

```sh
cd tools
python3 -m unittest tests.test_nvms -v
PYTHONPATH=src python3 -m miband6lab nvms
PYTHONPATH=src python3 -m miband6lab nvms --json
```

Evidence addresses are payload offsets in the official `1.0.6.20` image
(linked at 0): table `0x217ad8`, init `0xe79f8`, open `0xe7aa0`, slot
selection `0x5512c`, header write `0x53ec4`, write helper `0x53e60`.

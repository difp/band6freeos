# Boot chain: what the ROM checks, and why `HMFWSIGN` is not one of them

This note closes the last static question in the no-open path: does the
bootloader verify the Huami `HMFWSIGN` trailer before running the image?

Short answer: **no**. The DA1469x boot ROM does not know `HMFWSIGN`; the only
boot-time signature check is the optional Ed25519 Secure Boot, and the shipped
image does not carry that signature.

## The chain

Per the DA1469x datasheet (R18DS0049EE0340 rev. 3.4, pp. 114-115 and 121):

1. **Initialization** — LDOs, power domains, OTP, QSPI, clocks.
2. **Configuration Script** — from OTP at `0x0C00` or from the start of QSPI
   flash. This is where `SECURE_BOOT` and `FORCE_DEBUGGER_OFF` live.
3. **Retrieve Application Code** — find a valid product header (`Pp`) and its
   active firmware image address. In development mode the ROM can boot from
   UART instead.
4. **Device Administration** — compare the product header's *active* and
   *upgrade* image addresses. If they differ, an update is pending. Firmware
   validation runs **only if the secure boot bit is set** (section 6.7.4).
5. **Load Image** — set up QSPI and the cache, copy the IVT to RAM, remap
   address zero to the active QSPI image, and run it (section 6.7.5).

There is no intermediate Huami bootloader in this chain. The image header is
the `Qq` structure; its payload starts with the application's vector table.
The DFU updater runs inside the application, writes the new image to the
firmware partition and patches the product header, and the ROM picks it up on
the next reset. This also explains why the official image is linked at 0: the
ROM remaps address zero to the active image.

Corroboration from the firmware itself: the DFU module registry at payload
`0x194ec0` has only firmware, font, resources, compressed resources and
watchface/UIHH. There is no bootloader file type, so a Huami update cannot
replace a bootloader even in principle.

### The two firmware slots

The recovered NVMS table gives the updater two application slots:

| Slot | NVMS id | Offset | Size |
|---|---|---|---|
| A | `0x11` | `0x2000` | `0x2FE000` |
| B | `0x12` | `0x400000` | `0x2FE000` |

The updater reads the active address from the product header and writes the
new image to the **inactive** slot. It then stores that slot's offset at
product-header `+6`. The active slot is not touched during the transfer; the
product-header rewrite is the commit point. Details and the instruction
trace: [flash-layout.md](flash-layout.md).

The datasheet does not spell out the commit step after that write, so two
things remain unknown: whether the ROM boots the update slot directly or
copies it, and whether anything sets `active = update` after a successful
boot. The first test (re-sending the official image) is unaffected. A second
update from a custom image is not, which is why custom images go last.


## What the ROM would check, if Secure Boot were on

Secure Boot is enabled by `SECURE_BOOT_REG[SECURE_BOOT]` in the configuration
script (datasheet 6.11.2). The ROM then verifies an **Ed25519** signature
stored in the image header's security section:

```
Qq header
  0x22  type 0xAA22  (security section)
  0x24  length
         0xAA33    (signature section)
         ...
```

The signature is calculated over the image (and the device-administration
section, when present). The key is an ECC key from OTP, and it can be revoked
through a key-revocation record.

This is a different signature from Huami's `HMFWSIGN`:

| | DA1469x Secure Boot | Huami `HMFWSIGN` |
|---|---|---|
| Algorithm | Ed25519 | ECDSA secp256k1 / SHA-256 |
| Where | `Qq` security section `0xAA22` / `0xAA33` | 32-byte trailer after the payload |
| Checked by | ROM booter | DFU `validate` command in the application |
| Covered bytes | image (+ admin section) | whole `.fw` up to the signature |

## Evidence that it is off on the shipped image

The official `1.0.6.20` file has:

```
0x22: aa 22 00 00   security section, length 0
0x26: aa 44 00 00   device administration section, length 0
```

There is no `AA 33` signature section anywhere in the header, and the rest of
the header up to `0x400` is `0xFF`. If `SECURE_BOOT` were set, the ROM would
reject this image and the band would not boot — but this is the image the band
ships and runs. Therefore Secure Boot is off for this device, and the ROM does
not perform any signature check on the application. `HMFWSIGN` is not even
present in the boot path: it is a Huami file-format trailer consumed by the
DFU module.

The same conclusion is supported empirically by the Mi Band 4 (also DA14697):
patched images with an invalid `HMFWSIGN` boot there.

## What is still unproven

Not the signature check. The remaining unknowns are mechanical:

- the exact firmware-partition choice and product-header contents: the slots
  are known (`0x2000` / `0x400000`) and the updater patches only the update
  address, but the *current* active address can only be read from the
  product header (a flash dump, or a read-only BLE query if one exposes it);
  the base-0 build does not depend on it;
- whether a base-0 Zephyr image satisfies the IVT/remap contract on real
  silicon (a dev kit or the band);
- whether the updater's product-header write leaves the band bootable (the
  vendor code is the one doing it, but it is only proven by a real update);
- who commits `active = update` after a successful boot, and therefore what
  a second update does (see [flash-layout.md](flash-layout.md)).

Recovery without opening is still not guaranteed if any of those go wrong.

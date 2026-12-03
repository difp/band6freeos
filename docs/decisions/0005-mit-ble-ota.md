# ADR 0005: MIT-only firmware, BLE as a requirement, and the OTA boot path

- Status: accepted (updated 2026-11-30)
- Date: 2026-11-28
- Supersedes: ADR 0004 decisions 1 (partly) and 2

## Context

Two user decisions changed the v1 plan:

1. The firmware must be **fully MIT**.
2. BLE is **mandatory**, because updates are expected to go over BLE.

Checking the actual licenses corrected an earlier assumption: neographics is
MIT, not GPL. The real obstacles are elsewhere:

- FreeRTOS 9.0.0 is GPLv2 + exception; FreeRTOS 11 is MIT.
- btstack is BSD-3 with a non-commercial clause, so it is not MIT.
- The Renesas/Dialog BLE SDK is proprietary. The CMAC controller image is
  also proprietary, but it is shipped inside the stock payload and is not
  part of the MIT artifact: the MIT firmware can read it from the untouched
  stock slot and load it, as the stock firmware does (2026-11-30 finding).
- `libpebble2` is MIT; the Pebble resource license is still unchecked.

The stock DFU (`D5`) verifies `HMFWSIGN` on the band, so a direct
`D2(type=0)` install is blocked. The `0x82` decompressor overflow is the
exception: it can run a RAM image and can also stage a real `Qq` image in the
inactive slot and patch `Pp+6`. The ROM itself does not check `HMFWSIGN`, so
the staged image can boot. A version-patched image through the normal path
was rejected on hardware on 2026-11-28 (`status=0x43 FAILED`); the overflow
path is offline only. The full decision matrix is in
[install-path-answer.md](../install-path-answer.md).

## Decision

1. **License:** distribute the firmware under MIT only. Keep neographics
   (MIT), replace FreeRTOS 9 with FreeRTOS 11 (MIT), replace btstack with
   NimBLE (Apache-2.0), and do not link the Renesas SDK into the MIT build.
2. **BLE:** BLE is a v1 requirement. The first install can go over BLE
   through the `0x82` decompressor overflow; SWD is the fallback for
   bring-up. The safe first BLE step is the RAM-only handoff: the `0x82`
   overflow can run a verified image from SRAM with no **active-slot** or
   `Pp` write (the `0x82` staging transfer still overwrites the inactive
   slot; 2026-11-30, offline PASS; see
   [the overflow experiment](../../experiments/2026-11-30-decompressor-overflow/README.md)
   §4.9). Audit caveats (2026-11-30): the `0x82` staging transfer overwrites
   the inactive slot; a lower-than-model `buf` writes 4 bytes at resource
   offset 6 instead of resetting; and the real `Pp.update` is unread. See
   [AUDIT.md](../../experiments/2026-11-30-decompressor-overflow/AUDIT.md).
   That proves first light but is not persistent. Subsequent updates use our
   own BLE OTA. The controller path (2026-11-30): keep the MIT host (NimBLE)
   and load the device's factory CMAC image from the stock slot, then speak
   HCI over a clean-room CMI transport. The datasheet §14.1/§14.2.1 gives
   HCI, and the vendor `ble_mgr` is the host, not the controller. The packet
   layer is ordinary H:4 in both directions: the RX parser `0x995c`
   accepts `01|opcode|plen|params` and `02|handle|len|data`, and the TX
   path `0x1d86` emits H:4 events/ACL.  The vendor frame
   `05|a0|a1|a2|len|payload` belongs to the controller's internal queue
   (builder `0x1401b8`, wrapper `0x1410ec`, dispatcher `0x95b8`/`0x4254`),
   not the mailbox wire format (corrected 2026-12-03). The blob is not redistributed. The transport ring is
   decoded: two 0x200-byte ring blocks (`0x0084ffe8`, `0x008501e8`), header
   `magic(0xa55a)/flags/wr/rd`, a 504-byte stream, a PDC signal and the
   `CMAC2SYS` IRQ ([docs/cmi-hci-transport.md](../cmi-hci-transport.md)).
   In the internal frame `a0` is a channel class: `0x0805` is an HCI command with
   the opcode in `a2` and the CMAC connection index in `a1`; `0x0806` is an
   event; `0x0801..0x0804` are data. The mapping is confirmed by 16 exact
   standard HCI parameter lengths and by the 18-entry opcode table at
   `0x14680`. The groups `0x0A00..0x0E00` are the application API to the
   stock `ble_mgr`, not CMAC traffic. The clean-room MIT driver is
   [`cmac_cmi.c`](../../experiments/2026-11-28-cmac/cmac_cmi.c); the
   extractor is
   [`hci_map.py`](../../experiments/2026-11-28-cmac/hci_map.py).
   The Renesas SDK
   (non-MIT build only) and an external nRF52 with NimBLE (MIT, hardware mod)
   remain fallbacks. The stock slot must never be erased, because it is the
   source of the CMAC image.
3. **Boot:** the first bring-up image is base-0. For OTA with automatic
   rollback, add a stage-1 boot manager in slot A and link the OS at
   `0x16400400` (QSPI window + slot B + `Qq` header). For the first
   persistent trial over BLE, keep `Pp.active` on the stock slot and
   `Pp.update` on the custom slot; stage-1 counts failed boots and writes
   `update = active` after N attempts. The ROM does not commit the product
   header (AN-B-093 §4.3.10); do not rely on an SDK commit that was not
   found in `1.0.6.20`. Decide before the first OTA; without stage-1, a
   failed OTA is a bootloop recovered only over SWD.
4. **Acceptance:** a phone can connect to the BLE transport; OTA writes the
   inactive slot and reboots; the device rolls back after N failed boots if
   stage-1 is used.

## Consequences

- BLE is now a blocking design decision, not an optional track.
- Replacing btstack with NimBLE is a substantial port: GAP/GATT/SMP and the
  Pebble PPoGATT integration.
- A fully MIT image cannot use the vendor BLE SDK; if the SDK is chosen for
  speed, it is a separate, clearly marked non-MIT build.
- The factory CMAC image is a device resource, not a distribution artifact.
  The stock slot that carries it must be preserved; stage-1 keeps
  `Pp.active` there, and any later commit needs a second copy of the blob.
- The remaining BLE work is the MIT CMI/HCI driver and NimBLE integration,
  not a controller bring-up or protocol reverse-engineering: the controller
  is already in the stock payload, its HCI interface is documented at the
  protocol level, and the shared-memory ring format is specified.
- OTA without a boot manager is not safe against a bad image. The known-good
  slot protects the transfer, not the boot.
- The repo and host tools stay MIT; the license of the shipped image is the
  constraint.

## Alternatives

- **GPL firmware image** (accept neographics/FreeRTOS terms): rejected by the
  user.
- **v1 without BLE**: rejected; BLE is required for updates.
- **Vendor SDK in the main build**: rejected under the MIT policy; allowed
  only as a separate non-MIT build.
- **Clean-room CMAC firmware** (write a new BLE controller for the M0+):
  rejected as unrealistic without public ISA/radio documentation. Reusing the
  device's factory image is the chosen route.
- **"Fully MIT" meaning no proprietary instruction ever executes**: rejected
  as impossible on this SoC, because the ROM and the CMAC image are
  proprietary; it would also reject the stock band.
- **Keep btstack**: rejected; the non-commercial clause is incompatible with
  an MIT distribution.
- **No stage-1 boot manager**: accepted only if SWD recovery is acceptable
  after every failed OTA.

# ADR 0006: Risk gate for the first live `0x82` run

- Status: proposed (owner decision required)
- Date: 2026-11-30
- Related: [`AUDIT.md`](../../experiments/2026-11-30-decompressor-overflow/AUDIT.md),
  [`install-path-answer.md`](../install-path-answer.md),
  [`dfu-state-machine.md`](../dfu-state-machine.md),
  [`CALIBRATION.md`](../../experiments/2026-11-28-cmac/CALIBRATION.md)

## Context

The only no-open install path is the `type 0x82` decompressor overflow. The
RAM-only variant (`stage82.py --mode ram`) does **not** write `Pp`, the active
slot or the stock slot, but it is not a no-write run:

1. `D3` writes the staging stream to the **inactive slot**. This is the normal
   `0x82` state; the band is expected to survive it, but the inactive slot is
   no longer a bootable copy until an official reflash.
2. `0x545b8` loads the resource write device from `*0x2007ad60` **before**
   calling `0x54d40`, and `0x54d40` writes the first decompressed block
   (0x1000 bytes per block, two blocks = 8 KiB) to **NVMS partition 8** before
   control is hijacked. This write cannot be removed without breaking the
   path: `0x54d40` returns an error if the write fails, and then there is no
   hijack.
3. The staged first blocks are the real sectors 0–1 of
   `PANGU_L_59.res`, so the write is idempotent **only if the band's resource
   partition is version 59**. The resource version is not exposed by the
   Device Information service, and the DFU protocol has no read command.
4. The decompressor buffer address `buf = 0x20014f70` is a model, not a
   live measurement. It is backed by the post-boot heap snapshot and the
   real allocator trace, and a whole-image malloc census shows no live
   allocation larger than the 0xb50 small-chunk slack on the update path
   (AUDIT §R). A downward miss leaves the real resource handle in
   `*0x2007ad60` and the post-return writes 4 bytes into the resource header;
   an upward miss leaves zero in the handle (no-op, no writes) or aborts
   before the read. Neither touches `Pp` or the active slot.
5. `Pp.active` / `Pp.update` have not been read. If `Pp.update` already points
   at the inactive slot, the ROM may treat the `D3` staging as an update.
   AN-B-093 §4.3.10 says the ROM does not commit `Pp`, and no SDK commit was
   found in `1.0.6.20`, but the field itself is unread.
6. There is no visible success signal. The RAM marker is lost on reset; the
   only oracle is the delay between `D6` and the reconnect (`SYSRESETREQ`
   after a bounded loop).

## Preflight evidence

**Host-side, 2026-11-30.** The official resource file is the one the stock app
ships, and the existing CLI can validate its header and dry-run the transfer
without touching the band:

```
$ python3 -m miband6lab huami PANGU_L_59.res
type: resources; size: 2854086; res ver: 59;
crc16: 0xf7a5; crc32: 0xb6d62cfa

$ python3 -m miband6lab dfu flash PANGU_L_59.res --type resources
type: resources; size: 2854086; crc32: 0xb6d62cfa;
signature: absent (no HMFWSIGN trailer); dry run: nothing was sent
```

The `.res` has no `HMFWSIGN` trailer: the resource path is gated by the
module CRC/format, not by the firmware signature. This is why forcing v59
is a normal stock operation, not a custom-image install.

**Stability evidence, 2026-11-30.** Offline hardening and static bounds:

- the first image now has a real 32-entry vector table at `image+0x80` and
  a fault handler at `+0x40` that does `SYSRESETREQ`; the stack is
  `0x2007c000` and the marker `0x2007cf00`, below the unreserved top 4 KiB;
- `build_ram` rejects an image that overlaps the CMAC region, a stack inside
  the read window and a stack in `0x2007f000..`;
- the read `0x20014f70..0x2007ad80` covers the CMAC region
  `0x20035400..0x20050c00`, so BLE dies with the handoff; the image and
  stack are outside that region;
- the stock WDOG reload (`0xb72`, `0x1fff` before sleep) bounds a hang to
  ~29–172 s, longer than the ~1.4 s image delay;
- the shift-tolerant `--mode ram-any` artifact (`stage_ram_reloc.S`)
  hijacks at every upward heap shift `0..0x5280` (19/19 cases that reach the
  read, `heap_sweep.py ... --any`): the fake-handle/vtable tables and the
  self-relocating shellcode compensate for `d = buf - 0x20014f70`, and the
  allocator quantises shifts by `0x20`. `Pp` and the active slot stay
  untouched (`unsafe outcomes: 0`).

The PoC variants `RAM handoff`, `RAM reset path`, `RAM corrupt-image guard`
and `RAM real-handle resource-write` all PASS with the new layout.

## Decision

1. **The full exploit must not run on the only band until the resource
   partition is known or forced to v59** (official `PANGU_L_59.res` update),
   unless the owner explicitly accepts a resource reflash as part of the
   test. The 8 KiB resource write is the dominant non-reset risk.
2. **The first handoff run should be on a second band or a DA14695 dev kit.**
   That target can absorb the `buf`/SRAM/watchdog unknowns and, with a
   debugger, measure `buf` and read `Pp`. The only band is the last step, not
   the first.
3. On the only band, the allowed order is:
   read-only preflight → official resource v59 update → RAM-only `D6` with
   the timing oracle → confirm `V1.0.6.20` → official firmware reflash to
   restore the inactive slot. Any earlier live write still needs explicit
   owner approval.
4. `Pp.active = update` remains forbidden until the CMAC blob is duplicated
   and stage-1 carries the A/B boot counter. The RAM-only run does not change
   that.
5. If the band stops advertising after a run and the official firmware and
   resource updates cannot restore it, the only remaining path is SWD
   (opening the band). That is the accepted tail risk, not a hidden one.

## Risk matrix

| Risk | Evidence | Severity | Mitigation |
|---|---|---|---|
| Resource partition 8 overwritten with v59 sectors if the band has another version | AUDIT A; `dfu huami PANGU_L_59.res` → `type: resources`, `res ver: 59` | high | flash the official resource first; keep `.res` for a BLE restore |
| Inactive slot becomes non-bootable staging | AUDIT A2; `0x5512c` opens the inactive slot | medium | official firmware reflash restores it |
| `buf` below model → 4-byte write to resource header | AUDIT A3/B; `--ram-real-handle` run | medium | accepted; resource reflash repairs it |
| `buf` above model → garbage handle / reset | AUDIT B | medium | **done**: `--mode ram-any` (AUDIT §S) hijacks every upward shift `0..0x5280` the heap can produce (19/19 read cases); above that D6 aborts before the read |
| `Pp.update` points at the inactive slot | AUDIT B2; field unread | high | read `Pp` on a dev kit; on the only band it stays an accepted unknown |
| No visible success signal | AUDIT C | high (for value, not safety) | timing oracle now; BLE cannot be the oracle because the read overwrites CMAC (AUDIT P1); motor/panel init or a dev kit later |
| Concurrent `malloc` overwrites the RAM image | AUDIT G | low | **done**: image moved to `0x20060000`, above the heap terminal `0x20033968`; `malloc` cannot return it |
| Top 4 KiB of SRAM not reserved | AUDIT H | low | **done**: `SP=0x2007c000`, marker `0x2007cf00`, `build_ram` rejects the top 4 KiB |
| Hang before `SYSRESETREQ` | AUDIT D | low | bounded loop + VTOR fault handler; WDOG `0xb72`/`0x1fff` gives a ~29–172 s fallback (AUDIT P2); charger/long-press recover |
| CMAC image/queues overwritten by the read, BLE dies | AUDIT P1; read window `0x20014f70..0x2007ad80` covers `0x20035400..0x20050c00` | medium (functional, not safety) | first image must not use BLE; success = reset timing/visible effect; the persistent MIT firmware reloads CMAC from the untouched stock slot |

## Consequences

- The live step is **not free**: the expected failure is a reset plus a
  firmware reflash; the realistic tail is a resource reflash, and the
  unacceptable tail is SWD.
- A single-band test without the resource preflight has a poor risk/benefit
  ratio: it can damage resources and still cannot prove that the custom image
  ran, because there is no visible signal.
- Offline work is not blocked: stage-1, the CMAC loader/driver and the
  resource preflight host path can be completed and tested without the
  band. The lower-stack and image-placement items are done:
  `SP=0x2007c000`, marker=`0x2007cf00`, image=`0x20060000` (above the
  heap terminal, outside CMAC).
- The answer to "can the first image be installed over BLE without opening
  the band?" remains yes, but the first **live** execution is gated on the
  resource idempotence and, preferably, a second target.

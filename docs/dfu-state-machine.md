# DFU state machine and module targets

Static analysis of the official Mi Band 6 `1.0.6.20` payload. Every address is
a payload address (file offset == address for `payload.bin`); the code is
Thumb. This note answers one question precisely:

> Can any *unsigned* file type reach the step that switches the boot slot?

**Answer: no.** The boot-slot switch is written only by the firmware module's
`finish` callback, and that callback is reachable only after `D5` has accepted
an ECDSA signature. Every other file type either ends in a different state or
writes to a different partition. The evidence is below.

## 1. Command dispatch

The `D0..D6` dispatcher is `0x52f48`. It parses the frame and jumps through a
`TBH` table at `0x52faa`:

| Command | Handler | Role |
|---|---|---|
| `D0` | `0x52fcc` | connection / protocol version |
| `D1` | `0x53024` | status; at `state == 5` calls `module+0x18` |
| `D2` | `0x530a0` | begin a file (type, size, index) |
| `D3` | `0x534d2` | start data transfer, sets `state = 1` |
| `D4` | `0x53822` | unknown / reject |
| `D5` | `0x53642` | validate |
| `D6` | `0x53774` | finish / commit |

The session object is a 0x48-byte structure at `*0x2005bc20`. Fields used here:

| Offset | Meaning |
|---|---|
| `+0x00` | `state` |
| `+0x02` | BLE connection handle |
| `+0x04` | update mode (`0` or `2`; only these are accepted by `D2`) |
| `+0x05` | file type (`0`, `1`, `2`, `8`, `0x82`) |
| `+0x08` | file size |
| `+0x10` | pointer to the static module table |
| `+0x30` | current 0x2000-byte RAM buffer descriptor |
| `+0x34` | bytes received so far |

## 2. States

| State | Set by | Meaning |
|---|---|---|
| `0` | `D2` (`0x53342`) | file selected, not started |
| `1` | `D3` (`0x5363c`) | receiving data |
| `2` | `D5` (`0x536d2`) | validation task queued |
| `3` | `D5` result (`0x52a84`) | validation succeeded, mode `0` or `2` |
| `4` | `D6` (`0x5381e`) | finish task queued |
| `5` | `D5` result (`0x52afe`) | validation succeeded, other mode |
| `6/7` | error paths | error |

The `D2` payload is parsed as `u8 type, u32 size, u32 crc, u16 chunk,
u8 mode` (`0x521d0`, `0x5221a`, `0x521f0`, `0x521d0`). `D2` accepts only
mode `0` or `2` (`0x53186`); anything else is rejected before the session is
touched. The mode is stored at session `+0x04`, the type at `+0x05`
(`0x53346`, `0x5338a`).

Two details matter:

- `D5` requires `state == 1` and `received >= size` (`0x53670`). It queues
  `module+0x0c` and sets `state = 2` (`0x536d2`).
- The result handler `0x52a68` sets `state = 3` when the callback returned
  `1` **and** `(mode & 0xfd) == 0` (`0x52a7c`), i.e. mode `0` or `2`.
  Any other mode goes to `state = 5`.
- `D6` requires `state == 3` (`0x53796`) and queues `module+0x10`.

Because `D2` only admits modes `0` and `2`, a successful validation always
ends in `state = 3`, for **every** file type. `D6` therefore reaches the
`finish` callback of types `1`, `8` and `0x82` as well — the earlier claim
that `state = 5` blocks them came from reading `+0x04` as the file type,
which is wrong.

## 3. Module table

The registry is at `0x194ec0`: pairs of `{u32 type, u32 table}`. The table
entries used by the dispatcher:

| `+0x00` | `+0x04` | `+0x08` | `+0x0c` | `+0x10` | `+0x18` | `+0x1c` |
|---|---|---|---|---|---|---|
| begin | parse | write | validate | finish | getter | start |

Recovered modules:

| Type | Table | Name | Begin limit | Target | Validate | Finish |
|---|---|---|---|---|---|---|
| `0x00` | `0x195c38` | firmware | `0x2FE000` | inactive slot (`0x5512c`) | **ECDSA** `0x53fe8` | `0x53ec5` patches Pp |
| `0x01` | `0x195e88` | font | `0x780000` | `*0x2007ad5c` | CRC `0x5425c` | `0x54328` |
| `0x02` | `0x195f34` | resources | `0x8C1000` | `*0x2007ad60` | CRC `0x547d4` | `0x547ac` writes 4 bytes |
| `0x82` | `0x195ed4` | compressed staging | `0x2FE000` | inactive slot (`0x5512c`) | CRC `0x544ec` | `0x545b8`, **reachable, unchecked length** |
| `0x08` | `0x195a60` | watchface/UIHH | `0x133000` | `*0x2005bc48` | CRC `0x53b68` | `0x53b00` |

Type `0x82` needs a note because its name is misleading. Its `begin` selects
the **inactive firmware slot** and its write callback (`0x54548`) stores the
incoming bytes there, CRC-only. Its `finish` (`0x545b8`) streams that staged
blob through the decompressor `0x54d40` and writes 0x1000-byte blocks to the
**resource device** `*0x2007ad60`, not back to the slot. The inactive slot is
only a *temp file* for the package; after `D6` it still holds the staging
stream and is **not** a bootable `Qq` image. Any exploit that wants to boot
from that slot has to copy the raw image to offset 0 itself (or point `Pp+6`
into the middle of the stream, which is untested).

This finish **is** reachable in `1.0.6.20`. `D2` accepts mode `0`/`2`, the
`D5` result handler `0x52a68` tests the mode at `+0x04` (not the file type),
and `D6` runs for `state == 3`. A `type 0x82` transfer with `mode 0` therefore
passes `D5` on CRC alone and reaches `0x545b8`. Confirmed live on the band on
2026-11-30 with a D5-only run of a 0x2420-byte `0x82` probe (`status=0x01`);
the CRC is computed over the staged file read back from the slot (`0x54998`),
so acceptance also proves the staging bytes are intact. The same probe through
`D6` returned `status=0x56`, the `0x545b8` error branch, and the band stayed on
`V1.0.6.20`.

Live confirmation of the full path (2026-12-01): the official `.res` files are
`RES_COMPRESSED` = type `0x82` (`NERES` at offset 9, version byte at offset 14,
matching `COMPRESSED_RES_HEADER_OFFSET = 0x9` in Gadgetbridge's
`HuamiFirmwareInfo`), not `RES` = type `0x02`. Type `0x02` writes raw bytes to
the resource partition and rejects a first chunk that does not start with
`NERES` (`0x54874`). For `0x82`, a full 2,854,086-byte upload plus `D5`
returned `10 d5 01` after 1.5 s, and `D6` of four real v59 blocks returned
`10 d6 01` in about 0.2 s, so the decompressor really writes resource sectors
0..3 and reports success. `D5` status codes on hardware: `0x07` =
`rx_total < size` (transfer incomplete), `0x05` = CRC mismatch, `0x01` =
success after reading the staged area back and CRC-ing it.


`0x545b8` is not harmless. `0x54d40` allocates a 0x1400-byte input buffer and
takes the 32-bit length field of each 9-byte block header as a read length
without comparing it with 0x1400 (`0x54e5e` → `0x52708`). A staged blob whose
first block declares `0x4000` bytes makes the device read 0x4000
attacker-controlled bytes into that 0x1400-byte heap buffer. The heap chunks
allocated immediately afterwards (the 0x1000 output buffer and the 4-byte
state word) fall inside the overwrite. The offline PoC with a `0x77600`-byte
block returns into an address taken from the staged file, but only because it
places the task stack at `SRAM_TOP - 0x20`. Full boot emulation corrects this:
the real DFU worker stack is `0x2000f490..0x20010490`, *below* the
decompressor buffer `0x20014f70`, and the read only writes upward, so it
cannot reach a saved return address on the band. Offline proof and addresses:
[experiments/2026-11-30-decompressor-overflow](../experiments/2026-11-30-decompressor-overflow/README.md)
(§4.6).

The upward overflow is still usable through the **resource handle pointer**:
`0x545b8` reloads `*0x2007ad60` after `0x54d40` returns and passes it to
`0x526c8`, whose `0xe7ad6` dispatches `vtable[+0xc]`. With a 0x65E10-byte
compressed overflow block the read reaches that global, and a fake handle at
`0x20017f70` (or, in the shift-tolerant `--mode ram-any` stream, the
matching table entry) gets control after the three `free()` calls. The
offline run
(real `malloc`/`free`, decompressor and control flow; read/erase/program
mocked) stops on the fake target with the fake handle in `r0`. The staging
stream needs two blocks: a real store block first (resource sector 0), then
the huge compressed block, because a store block's length must equal
`uncompressed + 9`. See §4.7 of the same README and `poc_bss.py`.

The same stream can carry a position-independent shellcode inside the
overflow block (`stage82.py --mode bss-ram`). The fake vtable points at
`0x2001c180`, the shellcode recomputes the inactive slot from `Pp`, copies
the raw image to slot offset 0, patches both `Pp` copies and requests a
reset. The image must sit *inside* the overflow block, not after it, because
`0x54d40` only returns 1 when the declared length reaches the file size.
`poc_full_bss.py` proves the whole chain for active A and active B (one
slot-independent artifact) and the fail-safe path; only SRAM execution,
interrupts over the clobbered `.bss` and watchdog timing remain untested on
hardware. See §4.8.

Audit notes (2026-11-29):

- `D5` for `0x82` (`0x544ec` → `0x54998`) allocates only a 4 KB buffer and
  streams the staged file in 4 KB chunks, so a 405 KB staging file passes
  D5 without a heap-size problem.
- The stock `Pp` writer `0x53e60` does erase / write / **read-back /
  memcmp** (`0xe7ad6`, `0xe7abc`, `0x1496b4`). The RAM shellcode now does
  the same: after `0x52628` it reads the destination and the source back
  and compares them, because `0x52628` ignores the program result. A
  silent write failure therefore resets without touching `Pp`;
  `--fail-program 5` proves it (`Pp untouched=True`).

Type `0x02` finish (`0x547ac`) calls the raw writer with the constant
resource header value at payload `0x171cf2`: `0x526c8(dev, 6, 0x171cf2, 4)`.
It writes four bytes at resource offset 6 and never opens `Pp`.

The size limits are literal comparisons in each `begin`:

```
0x54132  ldr r6, =0x2FE000 ; cmp r2, r6   ; type 0
0x543c2  cmp.w r2, #0x780000              ; type 1
0x5490e  ldr r4, =0x8C1000 ; cmp r2, r4   ; type 2
0x54670  ldr r6, =0x2FE000 ; cmp r2, r6   ; type 0x82
0x53d2a  ldr r6, =0x133000 ; cmp r2, r6   ; type 8
```

The two limits larger than a firmware slot are the resource partitions from
[flash-layout.md](flash-layout.md): `0x8C1000` is exactly partition `0x08`
(`0x139a000`..`0x1c5b000`), so type `2` does not write into the firmware
slots at all.

## 4. Where the boot slot is switched

`D6` calls `module+0x10`. Only the type-0 entry points at the product-header
writer. The path is:

1. `0x53ec5` opens partition `0x13` (product header).
2. It reads one byte from the inactive-slot device to get its QSPI pointer
   (`0x53ee4`), subtracts `0x36000000` to get the sector offset `r8`.
3. It reads the `Pp` header length at `+0x14`, loads `0x18 + length` bytes.
4. It stores `r8` at header `+6` — the *update address* (`0x53f6e`).
5. It recomputes the CRC16 over the header (`0x53f74` → `0xdcd08`) and writes
   the result at the end of the buffer.
6. It calls `0x53e60` twice: once with address `0x1000`, once with `0x0`.

`0x53e60` is an erase / write / read-back / compare helper:

```
0xe7ad6  write(obj, addr, buf, len)
0xe7abc  read (obj, addr, tmp, len)
0x1496b4 memcmp(tmp, buf, len)
```

The only call sites of `0x53e60` in the whole payload are inside `0x53ec5`
(`0x53f88` and `0x53fa0`). A byte-pattern scan of all Thumb `BL` instructions
confirms it: there is no other caller. Therefore **the product header can only
be changed by the type-0 finish**.

## 5. Why the type/module pairing cannot be confused

`D2` calls `module+0x00` first (`0x53304`). Only if it returns `1` does it
store the session fields:

```
0x53342  strb r2, [r3]      ; state = 0  (r2 = 0)
0x53344  strh r5, [r3, #2]  ; connection
0x53346  strb r6, [r3, #4]  ; update mode (0 or 2)
0x5338a  strb r3, [sb, #5]  ; file type
...
0x5339a  str  r3, [sb, #0x10] ; module table pointer
```

Both stores are in the same success path, with no call between them that can
fail or block. A failed `D2` returns before either store, leaving the previous
session unchanged. So `state == 3` cannot be reached with the CRC-validated
type `2` and a stale type-0 module pointer.

Note that the post-validation state is chosen from the **mode** at `+0x04`,
not from the file type at `+0x05`. That does not create a module/type
confusion, but it does mean the CRC-only modules are not blocked by the state
machine (see the `0x82` note above).

After `D5` succeeds, the data path is closed: the chunk handler `0x5387c`
requires `state == 1` (`0x538a2`). There is no window to rewrite the
just-validated bytes before `D6`.

The type-0 validator `0x53fe8` calls `0x54a8c` with the inactive-slot device
and the file size. `0x54a8c` reads the bytes back through the same device,
parses the `HMFWSIGN` trailer and verifies ECDSA. It is not a presence check;
the implementation was audited separately in
[signature-and-bypass.md](signature-and-bypass.md).

## 6. Result

| Route | Why it cannot install an unsigned image |
|---|---|
| `D2(type=0) → data → D6` | `D6` needs `state == 3`; only `D5` sets it, and `D5` runs ECDSA |
| `D2(type=2) → D5(CRC) → D6` | type-2 `finish` (`0x547ac`) only writes 4 bytes into the resource partition; no Pp write |
| `D2(type=0x82, mode=0/2) → D5(CRC) → D6` | finish is reachable and runs `0x54d40`; its block length is not bounded, so it overflows a 0x1400 heap buffer and can hijack the return address (offline PoC); it writes decompressed output to the resource partition, so the slot needs its own copy step |
| type confusion | type and module pointer are stored together after `begin` succeeds |
| overwrite after validation | chunk handler requires `state == 1` |
| write into another slot | begin limits keep each type inside its own partition; type 2 is 9 MB resources, not a slot |
| stale/partial image | finish writes Pp only after `D5`; a power loss during data leaves the old slot bootable |

This closes the module/state-machine route for a **direct** unsigned commit:
the only `Pp` writer is still the type-0 `finish`, and its validate callback
is still ECDSA. What remains:

- **A.** a memory-safety bug reachable **before** validation. One is now
  confirmed: the `type 0x82` decompressor reads an unbounded block length into
  a 0x1400-byte heap buffer, and that path is CRC-only and reaches `D6`. An
  offline chain now turns the overwrite into code execution in the inactive
  slot, copies the raw image to offset 0 and patches `Pp`; the remaining
  unknown is the heap base that sets the required overflow length
  ([experiments/2026-11-30-decompressor-overflow](../experiments/2026-11-30-decompressor-overflow/README.md));
- **B.** an older signed official image whose updater is weaker (needs an
  archive that is actually downloadable);
- **C.** one-time SWD/JTAG, then our own BLE OTA.

Public Mi Band 6 firmware is available from `schakal.ru` (see
[signature-and-bypass.md](signature-and-bypass.md)); `1.0.0.34` and `1.0.1.36`
were downloaded and audited, and both use the same ECDSA verifier. The
factory `0.1.0.49` is not in that archive.

## 7. How to reproduce

The audit is also a command, so the result is machine-checked rather than
trusting this document:

```sh
PYTHONPATH=tools/src python3 -m miband6lab dfu audit-modules PANGU_L_1.0.6.20.fw
```

It extracts the `Qq` payload, reads the module registry, and asserts:

- all five types are present with `begin`/`parse`/`write`/`validate`/`finish`;
- the ECDSA verifier has exactly one `BL` caller, inside the type-0 `validate`;
- the product-header writer is called only from inside the type-0 `finish`;
- the type-0 `finish` has no direct `BL` callers (reachable only via the table,
  i.e. after `D5`).

Exit status is non-zero if any check fails. The implementation is
`tools/src/miband6lab/modules.py`; tests build a synthetic table so the check
is exercised without the official image (`tools/tests/test_modules.py`).

The addresses are version-specific. For the older official `1.0.0.34` payload
the same check passes with its own addresses, which closes the "downgrade to a
weaker DFU" idea for that image:

```sh
PYTHONPATH=tools/src python3 -m miband6lab dfu audit-modules \
    PANGU_L_1.0.0.34.fw \
    --registry 0x15108c --ecdsa 0x48f00 --writer 0x482d4
```

The addresses above are stable for `1.0.6.20` and can be re-checked with a
linear disassembler (Capstone, Thumb) on the extracted payload:

```sh
# payload.bin is the Qq payload: file offset == address
python3 - <<'PY'
from capstone import *
d = open("payload.bin", "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
for ins in md.disasm(d[0x53642:0x53774], 0x53642):   # D5
    print(f"{ins.address:06x}: {ins.mnemonic:<8} {ins.op_str}")
PY
```

The module registry and tables can be read directly:

```python
import struct
d = open("payload.bin", "rb").read()
for i in range(5):
    t, p = struct.unpack_from("<II", d, 0x194ec0 + i * 8)
    print(hex(t), hex(p), [hex(x) for x in struct.unpack_from("<7I", d, p)])
```

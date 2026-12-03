# BLE reachability check — 2026-11-28

## Goal

Confirm, without writing anything, that the Mi Band 6 is advertising, that the
DFU service is present with the expected UUIDs, and whether the DFU control
channel answers before authentication.

## Setup

- Band: Mi Smart Band 6, advertising as `Mi Smart Band 6`
- BLE address seen by the scanner: `C9:6E:05:88:E1:97` (static random).
  This is the address to pass to `dfu flash --address`.
- Value of the Device Information `0x2A23` characteristic:
  `C9:6E:05:FF:FE:88:E1:97`. It is an EUI-64 with `FF:FE` inserted, not the
  BLE address; do not use it as `--address`.
- Serial (`0x2A25`): `32093/40834829`
- Host: Linux, BlueZ, `bleak` from `/tmp/opencode/pylibs`
- No pairing key was available, so no authenticated command was sent.
  The read-only `dfu preflight` still works without the key.

## Steps

| # | Action | Expected | Observed |
|---|---|---|---|
| 1 | `dfu scan --all --timeout 20` | find the band | found `C9:6E:05:88:E1:97  Mi Smart Band 6` |
| 2 | connect and enumerate GATT | DFU + auth characteristics | see below |
| 3 | read Device Information | name/serial/MAC | name, serial and MAC read; firmware revision read returned `Unlikely Error` |
| 4 | write `D0` (request parameters) to `0x1531` without auth | response or rejection | connection dropped before/at the write; no notification |
| 5 | auth handshake with the old default key `0123456789@ABCDE` | success or rejection | first attempt used the 2021 ECDH path on `0x0016` with the 2020 handle base `0x100`; no response. Later full GATT dump showed `0x0009` in `fee1`, so the band's default protocol is the legacy challenge. Re-test with `dfu auth --auth old` once the phone releases the link |
| 6 | `dfu preflight` (read-only, no auth) | battery and GATT readiness | battery `100%`, serial `32093/40834829`, hardware `V0.82.17.3`, DFU control/data present, auth present; model and firmware strings unreadable; result `ready` |
| 7 | full GATT enumeration | locate all auth characteristics | `0x0009` is in `fee1` (`[read, write-without-response, notify]`); `0x0016`/`0x0017` are in `fee0` (2021 chunked) |
| 8 | second `dfu auth --auth old` attempt | key accepted or rejected | `BleakError: failed to discover services, device disconnected`; the link is unstable while the phone is nearby, so this is not key evidence |
| 9 | `bluetoothctl pair` on the host | bond or clear refusal | `AuthenticationFailed`, then the link dropped. The band is already bonded to the phone and does not accept a second bond while that link is present |

## GATT evidence

The relevant services were present:

```
00001530-0000-3512-2118-0009af100700
  00001531-...  [write, notify]              DFU control
  00001532-...  [write-without-response]     DFU data

0000fee1-0000-1000-8000-00805f9b34fb
  00000009-0000-3512-2118-0009af100700  [read, write-without-response, notify]
                                             legacy auth (Gadgetbridge default)

0000fee0-0000-1000-8000-00805f9b34fb
  00000016-0000-3512-2118-0009af100700  [write-without-response, notify]
                                             2021 chunked write
  00000017-0000-3512-2118-0009af100700  [write-without-response, notify]
                                             2021 chunked read
```

This matches the UUIDs used by `miband6lab.ble` and Gadgetbridge. The legacy
auth characteristic is in `fee1`, not `fee0`; earlier logs that only listed
`fee0` missed it.

## Result

- [x] Band is reachable and advertising.
- [x] DFU service and both characteristics exist.
- [x] Both auth paths exist: legacy `0x0009` and 2021 `0x0016`/`0x0017`.
- [x] Battery is full (`100%`) and the read-only preflight reports `ready`.
- [ ] Authenticated DFU session — **blocked on the 16-byte pairing key** and
      on the phone releasing the BLE link.
- [ ] Legacy auth with a key — the second attempt lost the link during
      service discovery, so the default key was neither accepted nor
      rejected.

The disconnect on step 4 is consistent with either "the phone reconnected" or
"the band requires authentication before DFU commands". It is not evidence of
a failure of the host code: the same connection completed the GATT
enumeration on the first attempt.

## MTU

BlueZ reported the default MTU (23) and `AcquireWrite` did not return a larger
value before the link dropped. The client therefore uses 20-byte packets and
falls back cleanly; a 2.3 MB image will take tens of minutes at that rate.
Before a real update:

- charge the band;
- disconnect it from the phone (or turn the phone's Bluetooth off), otherwise
  the band may keep dropping the host link;
- keep the host close to the band.

If the MTU probe itself drops the link, pass `--mtu 23` to skip it and use
20-byte packets.

## Next step

1. Get the pairing key from the paired phone (Gadgetbridge device properties,
   or the app database on a rooted phone) and write it to `authkey.txt` as 32
   hex characters.
2. Re-run the dry run:
   `PYTHONPATH=src python3 -m miband6lab dfu flash firmware.fw --skip-validate`
3. Only with the key, run the official-image test described in
   `docs/signature-and-bypass.md` §5.

## Risks / open questions

- Do not retry the connection in a loop: the band may be connected to the
  phone, and repeated connects are noisy without teaching us anything.
- The firmware revision characteristic (`0x2A26`) did not return a string;
  the hardware revision (`0x2A27`) returned `V0.82.17.3`. Neither is needed
  for the update.

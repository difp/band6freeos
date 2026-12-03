# Official firmware 1.0.6.20 — 2026-11-28

## Goal

Get a local copy of the official global Mi Band 6 firmware and verify that it
is byte-identical to the image the band already runs, before using it as the
first DFU write.

## Source

The firmware archive is listed in the AmazWare / schakal.ru firmwarehouse
(device `212`, `Mi Band 6 Global - PANGU_L`):

```
https://schakal.ru/fw/Mi_Band_6_Global_PANGU_L_212/1.0.6.20_PANGU_L_202210182055.zip
```

The zip contains three files. Only the `.fw` is needed for the firmware
update; the `.res` and `.ft` are the matching resources and fonts.

| File | Size | MD5 |
|---|---|---|
| `1.0.6.20_PANGU_L_202210182055.zip` | 6,623,790 | `92913c222d391de2ec5095f417c33645` |
| `PANGU_L_1.0.6.20.fw` | 2,299,460 | `1514846d0ebf1a71bb4dd7258aa8f383` |
| `PANGU_L_59.res` | 2,854,086 | `22d80a32ac8472e3768027a9ceb35e59` |
| `PANGU_L_2.ft` | 7,519,077 | `5b2b15467d1c4b3b89db495140e26113` |

The `.fw` size and MD5 match the copy analyzed earlier, so the container,
signature and flash layout notes apply unchanged.

## Verification

```
$ python3 -m miband6lab dfu inspect PANGU_L_1.0.6.20.fw
file:      2299460 bytes
firmware:  1.0.6.20
container: Qq header at 0x0, header version 1.0.0.1,
           payload 0x400+2298340, crc32 ok
signature: HMFWSIGN at 0x2315e4
  signature check: valid (ECDSA secp256k1 / SHA-256)
image: payload 0x400+2298340, ivt 0x400, crc32 ok
structure: ok
updater limits: ok
dfu: firmware: 2299460 bytes, crc32 0x60a76f66
```

The dry run reports `safety: valid signature; the image is sent unchanged`, so
`dfu flash` needs no `--accept-brick-risk` for this file. The flag is
host-side only; the band's own check in `D5` always runs.

## Live result (2026-11-28)

The official image was written to the band over authenticated BLE DFU:

- 2021 ECDH auth with the Mi Fitness pairing key; session key derived;
- `D0` → chunk size `0x2000`; MTU 23 (20-byte packets);
- 2,299,460 bytes in 9 min 28 s, per-block CRC-16 acks;
- `D5` → `10 d5 01`, `D6` → `10 d6 01`, `D7` reboot;
- after reconnect: firmware `V1.0.6.20`, serial `32093/40834829`,
  hardware `V0.82.17.3`, battery 90% — the band boots and works.

A first attempt sent `D6` without `D5` (the old "bypass" idea). It produced no
notification and timed out at 100% upload. The band did not finalize. This is
why the client now always sends `D5` before `D6`, and why `--skip-validate`
only affects the host-side check.

## Local copy

The vendor files are **not** committed. The working copy for the live test is:

```
/tmp/opencode/fw/PANGU_L_1.0.6.20.fw
```

`/tmp` is volatile; re-download from the URL above and check the MD5 if the
file disappears.

## What this does not prove

- That a modified image can pass the band's own `D5` check. It is expected to
  be rejected (needs an unsigned-image test, ideally on a spare band).
- That the inactive-slot write was committed and booted. The version string is
  identical before and after, so this needs a flash dump or a second update.
- That the global image matches the band's region. The device is a global
  `Mi Smart Band 6` (`V0.82.17.3`); the Chinese NFC image is device `211`
  and is not used here.

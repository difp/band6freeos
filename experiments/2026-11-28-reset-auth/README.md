# Factory reset and auth probe — 2026-11-28

## Goal

After the on-device factory reset, find out whether the band accepts the
default pairing key, and whether the corrected 2021 auth framing works. No
DFU command and no flash write is involved.

## What changed

- The BLE address changed after the reset:
  `C9:6E:05:88:E1:97` → `F5:5C:81:92:FC:34` (static random).
- `dfu preflight` and `dfu auth` initially failed with
  `BleakError: failed to discover services, device disconnected`.
- `journalctl -u bluetooth` gave the real cause:

  ```
  src/device.c:new_auth() No agent available for request type 2
  device_confirm_passkey: Operation not permitted
  ```

  Request type 2 is SMP "Confirm Passkey". The band requires BLE bonding
  with passkey confirmation, and no agent was registered to confirm it.

## BLE bond

`tools/scripts/ble-agent.py` registers a BlueZ `DisplayYesNo` agent, prints
the passkey and confirms it. After starting it:

```
$ python3 scripts/ble-agent.py F5:5C:81:92:FC:34 --seconds 120
agent: registered for F5:5C:81:92:FC:34 for 120s
```

the next connection completed the bond:

```
$ bluetoothctl info F5:5C:81:92:FC:34
Paired: yes
Bonded: yes
```

The agent log did not print the passkey in this run; the bond was already in
place after the earlier pair attempt, or the kernel completed it without a
user confirmation. The link no longer drops at service discovery.

## Auth results

Both protocols were tested with the default key
`0123456789@ABCDE` (`30313233343536373839404142434445`):

| Protocol | Command | Result |
|---|---|---|
| legacy `0x0009` | `dfu auth --auth old --mtu 23` | `AuthError: ... status 0x07` |
| 2021 ECDH `0x0016/0x0017` | `dfu auth --auth new --mtu 23` | band replied with a valid chunked frame, payload `10 05 07` |

The 2021 reply proves the corrected framing (extended header, handle 1, one
public-key message) is accepted and the band answers. The status `0x07` is a
rejection, not a framing failure. Gadgetbridge documents `0x25` as its "wrong
key" code for this protocol; `0x07` is a different rejection code, but both
protocols rejecting the same key is consistent with "key does not match".

**The on-device factory reset did not restore the default pairing key.** The
band still has the random key set by the phone app.

No DFU command was sent and the flash was not touched.

## Next step

Recover the real 16-byte key from the phone:

1. Gadgetbridge: device → gear → **Auth Key**.
2. Zepp Life / Mi Fitness log: look for `huamiAuthKey=<32 hex>` in
   `XiaomiFit.device.log` or an exported log archive.
3. Rooted phone: the `authkey` string in the app's shared preferences.

Then repeat `dfu auth` with that key. Only after a successful auth should the
read-only preflight and the official-image flash be considered.

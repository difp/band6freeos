# Safety, legal and ethics

## Scope

This project is for **your own device**. Do not use it to attack, unlock, or
modify devices you do not own.

## Legal

- Do not redistribute Xiaomi firmware, resource files, or pairing keys.
- Do not publish another person's dump, MAC address, auth key, or account data.
- Reverse engineering for interoperability may be restricted in your
  jurisdiction; check local law.
- The project provides tools, not vendor firmware.

## Brick risk

The Mi Band 6 is glued and has no external recovery button. A bad flash can make
it unrecoverable without opening it again or replacing the board.

Rules:

1. Read and back up OTP and flash before writing anything.
2. Verify the backup by reading twice and comparing hashes.
3. Never write the running image slot first.
4. Validate the toolchain and image format on the dev kit.
5. Test RAM boot before flash boot.
6. Keep a written recovery procedure and the tools needed to execute it.

## Electrical

- Disconnect the battery before soldering.
- Do not puncture or bend the battery; a swollen battery is a fire risk.
- Use ESD protection; the SoC is sensitive.
- Check target voltage before connecting a debugger. J-Link does not power the
  target.
- Start at low SWD speed (1–4 MHz), increase only after a stable connection.
- Do not hot-plug the display FPC while powered.

## Thermal

- Heat the adhesive evenly; do not exceed ~80 °C at the surface.
- Do not use open flame.
- Let the device cool before measuring or powering.

## Data

- The stock firmware may contain your pairing key and health data. Treat dumps as
  personal data.
- Keep dumps out of git; use a private, encrypted backup.
- Redact MAC addresses and keys in public reports.

## Ethics

- Do not help bypass another person's device security.
- Do not distribute exploits as turnkey tools.
- Publish findings responsibly; give vendors time to respond.

# First session: one page

Print this or keep it open. Detail and rationale: [diagnostics.md](diagnostics.md).
Record everything in `experiments/YYYY-MM-DD/`.

## Before power

1. Band charged to 50–80 %, not hot, not swollen.
2. ESD-safe bench, grounded, clean tray, labelled screws.
3. Camera and light ready; macro or USB microscope.
4. J-Link, multimeter, fine probes, 0.1 mm wire, low-temperature solder.
5. `scripts/jlink/connect.jlink` and `dump.jlink` copied/read.
6. Empty `experiments/YYYY-MM-DD/{photos,dumps}/` created.

## Open

7. Heat the display edge evenly, ≤ 80 °C, no open flame.
8. Suction cup + plastic pry tool, slow around the perimeter.
9. Disconnect the battery **before** lifting the board.
10. Photograph both board sides; every chip marking, every test pad.
11. Confirm the SoC marking (`DA14697`) and the flash marking (`W25Q256JW`).
12. Number the test pads in the photo and in `hardware.md`.

## Map, unpowered

13. GND: continuity to battery negative / shield.
14. VBAT and VDD rails.
15. Candidate SWDIO/SWCLK: weak pulls, continuity to the SoC area.
16. Candidate UART TX: pull-up; check for boot activity later at 115200 8N1.
17. QSPI lines on the flash package: CS, CLK, D0–D3.
18. Stop. Do not solder yet if a test hook fits.

## Power and connect

19. Power the band normally; confirm it still boots and charges.
20. Probe candidate TX for boot bytes. Record them.
21. Connect J-Link **under reset** if plain connect fails:
    `JLinkExe -device DA14697 -if SWD -speed 4000 -autoconnect 1`.
22. Record IDCODE, core type, halt result, exact errors.
23. If connected: `savebin otp.bin, 0x10080000, 0x1000`.
24. If connected: `savebin flash.bin, 0x16000000, 0x2000000`.
25. Read both twice into different directories; `sha256sum`; `cmp`.
26. Copy the dumps to encrypted storage outside the repo.

## Decide

27. Run `miband6lab otp` and `miband6lab flash` on the copies.
28. Fill the OTP decision table in `diagnostics.md` (SWD / dev mode / secure boot).
29. If SWD works and secure boot is off or bypassable: plan the SRAM image.
30. If SWD is locked but UART development mode works: read via the ROM booter.
31. If both are locked: stop; reassess DaBootZone-class work or change target.

## Hard stops

- Battery hot, swollen or smelling.
- Current draw far above expectation.
- Debugger reports a locked device and there is no written plan.
- The original dump cannot be restored.
- Any step would write OTP or flash. Not today.

## After

- Fill `experiments/log-template.md`.
- Update `STATUS.md` and `docs/hardware.md`.
- Back up photos and dumps; redact MAC/keys before sharing.

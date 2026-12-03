# ADR 0002: Read-only reconnaissance before the first flash write

- Status: accepted
- Date: 2026-11-27

## Context

The Mi Band 6 boots from a 32 MB QSPI flash through the DA1469x boot ROM. The
ROM checks a product header and, if `SECURE_BOOT` is set in OTP, an Ed25519
signature. OTP can also set `FORCE_DEBUGGER_OFF`, which permanently disables the
M33 debug port. The band is glued and has no external recovery button.

Zephyr produces a normal ELF/bin, while the DA1469x boot ROM expects a product
header plus an image header at a 4 KB-aligned address. `ezFlashCLI` can create
that layout, but its exact behaviour with a Zephyr image has not been verified
on this board, and a wrong write can leave the band unbootable.

## Decision

1. The first sessions are read-only: connect, halt, dump OTP and flash twice,
   compare hashes, and analyze the dump on the host.
2. The first code execution is an SRAM image loaded through GDB
   (`CONFIG_XIP=n`), never a flash write.
3. The board file enables only the J-Link runner. `ezflashcli` stays commented
   out until the image layout and the recovery path are proven on a DA1469x dev
   kit.
4. A flash write is allowed only when all of the following exist:
   - a verified OTP dump and a verified full-flash dump;
   - a tested recovery procedure (SWD or ROM development mode);
   - a dev-kit-validated image with the correct product/image headers;
   - a written rollback plan, preferably writing the inactive slot first.

## Consequences

- The project cannot brick the band during the reconnaissance phase.
- We must resolve the Zephyr-to-DA1469x image wrapping before Phase F.
- The dev kit becomes a required tool for the first flash milestone, not just a
  convenience.
- If OTP disables both SWD and development mode, the project stops at the
  DaBootZone research decision instead of attempting a blind write.

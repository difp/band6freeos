# qspi-probe-report

- PASS: overflow returned 08 01
- PASS: M6P2 response received
- PASS: JEDEC is not erased/absent — EF 80 19
- PASS: JEDEC capacity matches 32 MiB (0x19) — 0x19
- PASS: JEDEC is a known 32 MiB part — Winbond W25Q256JW (1.8 V)
- PASS: SR1 is not busy — 0x00
- PASS: SR1 has no write enable — 0x00
- PASS: SR2 reports quad enable (QE, bit 1) — 0x02
- PASS: CTRLMODE before has AUTO — 0x25b3
- PASS: manual mode cleared AUTO — 0x25be
- PASS: manual mode drives IO2/IO3 high (0x3C) — 0x25be
- PASS: CTRLMODE restored exactly — 0x25b3 vs 0x25b3
- PASS: PRIMASK was saved (0 or 1) — 0
- PASS: real gate restored (02 01)

Result: PASS (0 problem(s))

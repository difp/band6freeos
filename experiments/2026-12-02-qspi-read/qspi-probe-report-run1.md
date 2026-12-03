# qspi-probe-report

- PASS: overflow returned 08 01
- PASS: M6P1 response received
- PASS: JEDEC is not erased/absent — EF 80 19
- PASS: JEDEC capacity matches 32 MiB (0x19) — 0x19
- FAIL: JEDEC is a known 32 MiB part — unknown
- PASS: SR1 is not busy — 0x00
- PASS: SR1 has no write enable — 0x00
- FAIL: CTRLBUS before is quad (4) — 0x0
- PASS: CTRLMODE before has AUTO — 0x25b3
- PASS: manual mode cleared AUTO — 0x25be
- PASS: manual mode drives IO2/IO3 high (0x3C) — 0x25be
- FAIL: manual CTRLBUS is the CS release (0x10) — 0x0
- PASS: CTRLMODE restored exactly — 0x25b3 vs 0x25b3
- FAIL: CTRLBUS restored exactly — 0x2020202 vs 0x0
- PASS: PRIMASK was saved (0 or 1) — 0
- PASS: real gate restored (02 01)

Result: FAIL (4 problem(s))

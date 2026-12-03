# probe-report

- PASS: overflow returned 08 01
- PASS: single 9 B: reply count == 1 — 1
- PASS: single 9 B: parsed len == request len — 9 vs 9
- PASS: multi 25 B: reply count == 1 — 1
- FAIL: multi 25 B: parsed len == request len — 9 vs 25
- PASS: multi 40 B: reply count == 1 — 1
- FAIL: multi 40 B: parsed len == request len — 9 vs 40
- PASS: real gate restored (02 01)

Result: FAIL (2 problem(s))

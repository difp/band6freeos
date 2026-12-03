# g1-write-report

- PASS: install probe read
- PASS: pre-read 4096 bytes
- PASS: erase reply — status=0x38000000
- PASS: sector is FF after erase — f47a8ec3e9aff231
- PASS: all 16 program replies — 0x1 0x1 0x1 0x1
- PASS: programmed bytes match — 4731a55ac33c99660ff012ed7ee78118
- PASS: rest of the page still FF
- PASS: second erase reply — status=0x38000000
- PASS: sector back to FF — f47a8ec3e9aff231
- PASS: real gate restored (02 01)

Result: PASS (0 problem(s))

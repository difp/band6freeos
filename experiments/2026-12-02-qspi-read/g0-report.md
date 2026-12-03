# G0 read-only verification

- PASS: overflow returned 08 01
- PASS: install probe read 16 bytes
- PASS: Pp region matches reference — 31bcf87be0c5c1ca
- PASS: Pp @0x0 fields + CRC16 — crc=0xe9ad
- PASS: Pp @0x1000 fields + CRC16 — crc=0xe9ad
- PASS: slot A holds a Qq image
- PASS: slot A head == chainloader stage-1
- PASS: slot B head matches reference
- PASS: slot B is Qq
- PASS: stock image CRC-32 == 0x60A76F66 — 0x60a76f66
- PASS: tail anchor 0x631644 matches
- PASS: tail anchor 0x632000 matches
- PASS: tail anchor 0x632010 matches
- PASS: tail anchor 0x6fdfc0 matches
- PASS: tail staging == PANGU_L_59.res[0x232000:]
- PASS: real gate restored (02 01)

Result: PASS (0 problem(s))

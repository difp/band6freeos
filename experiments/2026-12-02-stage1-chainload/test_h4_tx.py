#!/usr/bin/env python3
"""Offline check of the plain-H:4 command TX path (BLE_HCI_TX_H4).

The factory CMAC mailbox consumer (image 0x995c) is an H:4 parser, not the
`05|a0|a1|a2|len` envelope: it takes the type byte as the channel (0x01
command, 0x02 ACL), reads opcode/plen, and length-checks the opcode against
its HCI table at 0x1597c.  This test runs the RAM-linked OS under Unicorn
with the preloaded peer events and checks that

  * the warn-up state machine still reaches ADVERTISING, and
  * the first bytes written to C2S are H:4 (`01 03 0c 00` Reset, then
    `01 01 10 00` Read Local Version).

SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import struct
import sys

from unicorn import UC_HOOK_MEM_WRITE

import test_full_boot as T

RESULT_ADVERTISING = 11  # BLE_HCI_ADVERTISING in ble_hci.h
CMI_FLAG_RESYNC = 0x0008
CMAC_PDC_TRIGGER = 0x50000294


def peer_sync(uc) -> None:
    """Emulate the CMAC acking the doorbell: rd := wr, clear RESYNC.

    The firmware defers the first frame until the peer snaps its read
    pointer; the offline peer is just a preloaded event stream, so it has
    to acknowledge the kick here.  The PDC entry table and the ack bit are
    also faked so bind() succeeds and notify() returns at once.
    """

    uc.mem_write(0x50000200, struct.pack("<I", 0x0000101A))  # entry match
    uc.mem_write(0x50000028, struct.pack("<I", 0x00000002))  # ack bit

    def on_write(uc_, access, address, size, value, user_data) -> None:
        if address != CMAC_PDC_TRIGGER:
            return
        flags = struct.unpack("<H", uc_.mem_read(T.CMAC_C2S + 2, 2))[0]
        if not flags & CMI_FLAG_RESYNC:
            return
        wr = struct.unpack("<H", uc_.mem_read(T.CMAC_C2S + 4, 2))[0]
        uc_.mem_write(T.CMAC_C2S + 6, struct.pack("<H", wr))
        uc_.mem_write(T.CMAC_C2S + 2,
                      struct.pack("<H", flags & ~CMI_FLAG_RESYNC & 0xFFFF))

    uc.hook_add(UC_HOOK_MEM_WRITE, on_write,
                begin=CMAC_PDC_TRIGGER, end=CMAC_PDC_TRIGGER + 3)


def main() -> int:
    T.WORK.mkdir(parents=True, exist_ok=True)

    base_fw = T.build_os()
    handoff, cmac = T.build_plan(base_fw)
    fields = struct.unpack("<18I", handoff)
    os_sp, counter_a, counter_b = fields[8], fields[14], fields[15]

    os_fw = T.build_os(link_ram=True, h4=True)
    payload = os_fw.read_bytes()[0x400:]
    os_sp, reset = struct.unpack_from("<II", payload, 0)
    os_vtor = reset & ~1

    shell = T.build_ramboot(T.RAM_IMAGE)
    uc = T.boot_ram(payload, shell, cmac, os_sp, T.RAM_IMAGE,
                    counter_a, counter_b, os_addr=T.RAM_IMAGE,
                    shell_addr=T.BUF, setup=peer_sync)

    result = struct.unpack("<14I", uc.mem_read(T.RESULT, 56))
    T.check("H:4 OS reached ADVERTISING",
            result[12] == RESULT_ADVERTISING, str(result[12]))
    T.check("H:4 OS last status is zero", result[13] == 0, str(result[13]))
    T.check("H:4 OS reports success", result[6] == T.MARKER_OK,
            hex(result[6]))

    ring = bytes(uc.mem_read(T.CMAC_C2S + 8, 16))
    reset = b"\x01\x03\x0c\x00"
    version = b"\x01\x01\x10\x00"
    T.check("C2S starts with H:4 Reset", ring[:4] == reset, ring[:4].hex(" "))
    T.check("C2S then carries Read Local Version",
            ring[4:8] == version, ring[4:8].hex(" "))
    T.check("no vendor envelope byte 0x05", ring[0] != 0x05,
            f"{ring[0]:#04x}")

    print(f"\n{'FAIL' if T.failures else 'PASS'}: "
          f"{T.failures} failure(s)")
    return 1 if T.failures else 0


if __name__ == "__main__":
    sys.exit(main())

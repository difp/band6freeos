#!/usr/bin/env python3
"""Clean-room model of the DA14697 CMI shared-memory transport.

This is the MIT reference design for the host <-> CMAC link on the Mi Band 6.
It is written from the *protocol facts* recovered from the stock 1.0.6.20
payload and from the band's factory CMAC image, not from any vendor source
file.  See docs/cmi-hci-transport.md for the evidence table.

Facts the model encodes
-----------------------
* CMAC code is copied to 0x00835400 (SYSRAM alias of 0x20035400).
* CMAC logical data is mapped as ``physical = DATA_BASE + (logical - 0x20000000)``
  with ``DATA_BASE = CODE_BASE + 0x16508`` (the CMAC startup at image+0x12638
  writes exactly this into CMI_DATA_BASE).  This is why the host sees the two
  rings at 0x0084ffe8 / 0x008501e8 while the CMAC code uses 0x200046e0 /
  0x200048e0.
* Two 0x200-byte mailbox blocks:

      struct cmi_mbox {
          uint16_t magic;    /* 0xa55a, written by the block owner */
          uint16_t flags;    /* flow control, bit3 = resync, bit4 = tx pending */
          uint16_t wr_off;   /* producer advances */
          uint16_t rd_off;   /* consumer advances */
          uint8_t  data[504];
      };

  The block at 0x84ffe8 is CMAC -> host, the block at 0x8501e8 is host -> CMAC.
* Offsets are byte indices in 0..504; the value 504 wraps to 0.
* A producer needs ``free > len`` (one byte is always left unused) so a full
  ring and an empty ring are distinguishable.
* The ring is a byte stream, but the two directions use different formats.
  Host -> CMAC uses the vendor message frame:

      05 | a0(2) | a1(2) | a2(2) | len(2) | payload[len]

  The type byte 0x05 is written by the host TX wrapper at 0x1410ec; the
  8-byte header is the stock 16-byte message header starting at +8
  (a0 at +8, a1 at +0xa, a2 at +0xc, len at +0xe).

  CMAC -> host is ordinary H:4: the CMAC TX path 0x1d86 prepends 0x04 for
  events and 0x02 for ACL data, and the ring producer 0xc3ac copies those
  bytes unchanged.  ``pack_h4_event()``/``pack_h4_acl()`` model that side.

  a0 is a *channel class*, not an HCI opcode.  On the `ble_mgr` <-> CMAC
  transport the classes are 0x0801..0x0804 (ACL/SCO/ISO data), 0x0805
  (HCI command), 0x0806 (HCI event) and 0x0807 (vendor).  For 0x0805 the
  HCI opcode lives in a2, a1 is the CMAC connection index and len is the
  standard HCI parameter length.  The 0x0A00/0x0B00/0x0C00/0x0D00/0x0E00
  groups are the *application* <-> `ble_mgr` API and never reach CMAC.
  The mapping is proven by 16 exact HCI parameter lengths and by the
  18-entry opcode table at CMAC 0x14680; see tools/src/miband6lab/hci.py
  and experiments/2026-11-28-cmac/hci_map.py.
* The 2019 `CMAC v1.0.0` blob therefore needs both encodings: the vendor
  envelope for commands sent to it, and a plain H:4 reassembler for the
  events/ACL it sends back.  The C driver in cmac_cmi.c implements both.

Run with --verify to re-check the literals in the stock payload and the
CMAC image, or with --selftest (the default) to exercise the model.
"""

from __future__ import annotations

import argparse
import os
import struct
import sys

CODE_BASE = 0x00835400          # SYSRAM alias of the CMAC image
IMAGE_SIZE = 0x16618            # 91,672 bytes
DATA_OFF = 0x16508              # CMI_DATA_BASE - CODE_BASE (CMAC startup)
DATA_BASE = CODE_BASE + DATA_OFF
LOGICAL_DATA = 0x20000000
MBOX_BYTES = 0x200
MBOX_DATA = 0x1F8               # 504
MBOX_MAGIC = 0xA55A

C2S_OFF = 0x1ADE8               # host -> CMAC
S2C_OFF = 0x1ABE8               # CMAC -> host
CTRL_OFF = 0x1AFE8              # 24-byte config block
MBOX_OFF = 0x1B000              # pointer stored in the stock driver

C2S_ADDR = CODE_BASE + C2S_OFF  # 0x0084FFE8
S2C_ADDR = CODE_BASE + S2C_OFF  # 0x008501E8
CTRL_ADDR = CODE_BASE + CTRL_OFF
MBOX_ADDR = CODE_BASE + MBOX_OFF

# The CMAC addresses the same blocks through its logical window.
CMAC_S2C_LOG = 0x200046E0
CMAC_C2S_LOG = 0x200048E0
CMAC_CTRL_LOG = 0x20004AE0

# Literals found in the stock payload (see --verify).
S2C_LITERAL = 0x0081ABE8        # code-base-relative, includes 0x800000 alias
C2S_LITERAL = 0x0081ADE8
CTRL_LITERAL = 0x0081AFE8
MBOX_LITERAL = 0x0081B000

# Vendor message framing.
CMI_MSG = 0x05                  # type byte written by the host TX wrapper
CMI_HDR = 8                     # a0, a1, a2, len after the type byte
CMI_FRAME_HDR = 1 + CMI_HDR     # 9 bytes including the type byte
CMI_MAX_PAYLOAD = 0xFFFF

# Flow-control bits observed in the stock driver and in the CMAC image.
FLAG_RESYNC = 0x0008            # consumer snaps rd := wr, then clears it
FLAG_TX_PENDING = 0x0010        # deferred write; retry when space frees

# --- Boot / configuration facts (host loader 0x1408e4, 0xe5eb0) ------------
#
# The CMAC image carries a 40-byte host parameter block at image+0x151bc.
# The host patches it in the RAM copy (never in flash) after the memcpy and
# before releasing the CMAC.  The block is read by CMAC code at 0xe0c0 with
# the image-relative literal 0x151bc; the CMAC address space is translated by
# CMI_CODE_BASE, so 0x151bc means physical CODE_BASE + 0x151bc.
IMG_PARAM_OFF = 0x151BC
IMG_PARAM_ADDR = CODE_BASE + IMG_PARAM_OFF
IMG_PARAM_SIZE = 0x28

# Defaults as shipped in the blob (before the host patches them).
PARAM_DEFAULT = bytes.fromhex(
    "00 08 23 45 67 89 00 02 00 00 f4 01 06 01 06 01"
    "01 00 f4 01 08 c4 14 00 0a 00 08 06 08 11 0a 01"
    "01 01 32 3c e8 03 00 00"
)

# (offset, width, value-or-calibration-id) written by the stock host.
# "cal:N" means the value of config/NVMS parameter N (read via 0xdf3fc).
PARAM_WRITES = (
    (0x00, 1, 1),          # set before release, cleared after start
    (0x08, 1, 0),
    (0x0A, 2, "cal:0x02"),
    (0x0C, 2, 0x0106),
    (0x0E, 2, 0x0106),
    (0x10, 1, 0),
    (0x12, 2, "cal:0x40"),
    (0x14, 1, "cal:0x41"),
    (0x15, 1, "cal:0x42"),
    (0x16, 2, "cal:0x43"),
    (0x18, 2, "cal:0x44"),
    (0x1A, 2, 0),
    (0x1C, 1, 0),
    (0x1D, 1, 0x0A),
    (0x1E, 1, 0x0A),
    (0x20, 1, 1),
    (0x21, 1, 1),
)

# Clock / reset registers used by the loader.
REG_CLK_RADIO = 0x50000010       # CLK_RADIO_REG
REG_SYS_STAT = 0x50000028        # SYS_STAT_REG
REG_CMI_CODE_BASE = 0x50050020
REG_CMI_DATA_BASE = 0x50050024
REG_CMI_SHARED_BASE = 0x50050028
REG_CMI_END = 0x5005002C
REG_BUSY_RESET = 0x50050078      # BUSY_RESET_REG
REG_PDC_SET_PENDING = 0x50000294
REG_TRNG = 0x30050000            # TRNG data register

# CLK_RADIO: clear CMAC_CLK_SEL (bit3) and CMAC_DIV (1:0), enable
# CMAC_CLK_ENABLE (bit2) and RFCU_ENABLE (bit5).
CLK_RADIO_MASK = 0x0B
CLK_RADIO_SET = 0x24

# BUSY_RESET: write master code 0x3 into all 16 BUSY fields.
BUSY_RESET_ALL = 0xFFFFFFFF

# Boot steps in order: (kind, target, payload).
def boot_steps(seed: int = 0):
    return [
        ("write32", REG_BUSY_RESET, BUSY_RESET_ALL),
        ("rmw32", REG_CLK_RADIO, (CLK_RADIO_MASK, CLK_RADIO_SET)),
        ("write32", REG_CMI_CODE_BASE, 0x20035400),
        ("write32", REG_CMI_DATA_BASE, 0),
        ("write32", REG_CMI_SHARED_BASE, 0),
        ("write32", REG_CMI_END, 0x20050BFF),
        ("copy", CODE_BASE | 0x800000, (0x0015260C, IMAGE_SIZE)),
        ("flag", IMG_PARAM_ADDR, 1),
        ("rmw32", REG_CLK_RADIO, (0x10, 0)),          # release sync reset
        ("write32", REG_CMI_DATA_BASE, 0x20035400 & 0x7FFFC),
        ("wait_ne", REG_CMI_DATA_BASE, 0x20035400 & 0x7FFFC),
        ("wait_eq", REG_CMI_SHARED_BASE, 0x20050BFF & 0xFFFFFC00),
        ("write32", 0x20007D4C, CODE_BASE + 0x81B000),
        ("write32", 0x20007D60, CODE_BASE + 0x81A194),
        ("write32", 0x20007D5C, CODE_BASE + 0x81A1D4),
        ("write32", 0x20007D58, CODE_BASE + 0x81A204),
        ("write32", 0x20007D54, CODE_BASE + 0x81A244),
        ("write32", CTRL_ADDR + 0x10, seed),
        ("param", IMG_PARAM_ADDR, PARAM_WRITES),
        ("flag", IMG_PARAM_ADDR, 0),
    ]


def apply_param_writes(cal=None, default=None):
    """Return the 40-byte RAM copy of the CMAC parameter block."""
    block = bytearray(default if default is not None else PARAM_DEFAULT)
    cal = cal or {}
    for off, width, value in PARAM_WRITES:
        if isinstance(value, str) and value.startswith("cal:"):
            value = cal.get(int(value[4:], 0), 0)
        block[off:off + width] = value.to_bytes(width, "little")
    return bytes(block)


class Ring:
    """One 0x200-byte CMI mailbox block."""

    def __init__(self, name: str, magic_writer: str):
        self.name = name
        self.magic_writer = magic_writer
        self.magic = 0
        self.flags = 0
        self.wr = 0
        self.rd = 0
        self.data = bytearray(MBOX_DATA)

    # -- producer side -------------------------------------------------
    def free(self) -> int:
        """Free bytes using the exact stock formula."""
        if self.wr < self.rd:
            return self.rd - self.wr - 1
        return MBOX_DATA - self.wr + self.rd

    def can_write(self, length: int) -> bool:
        # The stock code defers when free <= len, so a write needs free > len.
        return self.free() > length

    def write(self, payload: bytes) -> int:
        """Copy a whole packet, or nothing.

        The stock driver only starts a copy when ``free > len`` and never
        splits one packet across the ring boundary (it wraps the copy).
        """
        if not self.can_write(len(payload)):
            return 0
        for i, byte in enumerate(payload):
            self.data[(self.wr + i) % MBOX_DATA] = byte
        self.wr = (self.wr + len(payload)) % MBOX_DATA
        return len(payload)

    def write_deferred(self, payload: bytes) -> bool:
        """Producer policy: copy now, or mark TX_PENDING and retry later."""
        if self.can_write(len(payload)):
            self.write(payload)
            self.flags &= ~FLAG_TX_PENDING
            return True
        self.flags |= FLAG_TX_PENDING
        return False

    # -- consumer side -------------------------------------------------
    def has_data(self) -> bool:
        return self.rd != self.wr

    def read(self, length: int) -> bytes:
        out = bytearray()
        while len(out) < length and self.rd != self.wr:
            out.append(self.data[self.rd])
            self.rd = (self.rd + 1) % MBOX_DATA
        return bytes(out)

    def resync(self) -> None:
        """Consumer-side resync: drop partial data and clear the flag."""
        self.rd = self.wr
        self.flags &= ~FLAG_RESYNC

    def snapshot(self) -> dict:
        return {
            "name": self.name,
            "magic": self.magic,
            "flags": self.flags,
            "wr": self.wr,
            "rd": self.rd,
            "free": self.free(),
            "pending": len(self.data),
        }


class Transport:
    """The two rings plus the handshake they imply.

    Address roles (stock loader 0x140e60 writes the first ring's magic and
    waits for the second):

      * C2S at 0x008501E8 is host -> CMAC.  The host owns it: the loader
        writes 0xa55a and the resync flag there, and produces commands.
      * S2C at 0x0084FFE8 is CMAC -> host.  The CMAC writes its magic and
        produces H:4 events/ACL; the host only consumes it.
    """

    def __init__(self):
        self.c2s = Ring("c2s", "host")
        self.s2c = Ring("s2c", "cmac")

    def host_init(self) -> None:
        """What the stock loader does before the first packet."""
        self.c2s.magic = MBOX_MAGIC
        self.c2s.flags = FLAG_RESYNC       # stock writes 8 here
        self.c2s.wr = 0
        self.c2s.rd = 0
        self.c2s.data[:] = b"\x00" * MBOX_DATA

    def cmac_ready(self) -> bool:
        """The stock driver spins until the CMAC owns its block."""
        return self.s2c.magic == MBOX_MAGIC

    def send(self, packet: bytes) -> int:
        return self.c2s.write(packet)

    def poll(self, length: int) -> bytes:
        return self.s2c.read(length)


# ---------------------------------------------------------------------------
# Vendor message framing (CMAC v1.0.0 / stock ble_mgr)
# ---------------------------------------------------------------------------
def pack_msg(a0: int, a1: int, a2: int, payload: bytes = b"") -> bytes:
    """Build ``05 | a0 | a1 | a2 | len | payload``."""
    if len(payload) > CMI_MAX_PAYLOAD:
        raise ValueError("payload too large")
    for name, value in (("a0", a0), ("a1", a1), ("a2", a2)):
        if not 0 <= value <= 0xFFFF:
            raise ValueError(f"{name} out of range")
    return (bytes([CMI_MSG])
            + struct.pack("<HHHH", a0, a1, a2, len(payload))
            + payload)


def unpack_msg(frame: bytes):
    """Return ``(a0, a1, a2, payload)`` or raise ``ValueError``."""
    if len(frame) < CMI_FRAME_HDR:
        raise ValueError("short frame")
    if frame[0] != CMI_MSG:
        raise ValueError(f"bad type {frame[0]:#04x}")
    a0, a1, a2, length = struct.unpack_from("<HHHH", frame, 1)
    if len(frame) != CMI_FRAME_HDR + length:
        raise ValueError("length mismatch")
    return a0, a1, a2, frame[CMI_FRAME_HDR:]


def msg_total_length(buf: bytes) -> int:
    """Return the full frame length announced by a 9-byte header."""
    if len(buf) < CMI_FRAME_HDR:
        raise ValueError("short header")
    if buf[0] != CMI_MSG:
        raise ValueError(f"bad type {buf[0]:#04x}")
    return CMI_FRAME_HDR + struct.unpack_from("<H", buf, 7)[0]


def split_msgs(stream: bytes):
    """Yield complete vendor frames from a byte stream."""
    i = 0
    while i < len(stream):
        need = msg_total_length(stream[i:])
        if i + need > len(stream):
            return
        yield stream[i:i + need]
        i += need


# ---------------------------------------------------------------------------
# CMAC -> host H:4 framing
# ---------------------------------------------------------------------------
H4_ACL = 0x02
H4_SCO = 0x03
H4_EVT = 0x04
H4_ISO = 0x05


def pack_h4_event(code: int, params: bytes = b"") -> bytes:
    """Build ``04 | code | len | params`` (Command Complete is code 0x0e)."""
    if not 0 <= code <= 0xFF or len(params) > 0xFF:
        raise ValueError("event field out of range")
    return bytes([H4_EVT, code, len(params)]) + params


def pack_h4_acl(handle: int, data: bytes) -> bytes:
    """Build ``02 | handle | len | data`` (handle already includes flags)."""
    if not 0 <= handle <= 0xFFFF or len(data) > 0xFFFF:
        raise ValueError("ACL field out of range")
    return bytes([H4_ACL]) + struct.pack("<HH", handle, len(data)) + data


def split_h4(stream: bytes):
    """Yield complete H:4 packets from the CMAC -> host byte stream."""
    i = 0
    while i < len(stream):
        if i + 1 > len(stream):
            return
        typ = stream[i]
        if typ in (H4_ACL, H4_ISO):
            hdr = 4
        elif typ in (0x01, H4_SCO):
            hdr = 3
        elif typ == H4_EVT:
            hdr = 2
        else:
            raise ValueError(f"unknown H:4 type {typ:#04x}")
        if i + 1 + hdr > len(stream):
            return
        if typ in (H4_ACL, H4_ISO):
            length = struct.unpack_from("<H", stream, i + 3)[0]
        elif typ == H4_EVT:
            length = stream[i + 2]
        else:
            length = stream[i + 3]
        total = 1 + hdr + length
        if i + total > len(stream):
            return
        yield stream[i:i + total]
        i += total


# ---------------------------------------------------------------------------
# Self-tests
# ---------------------------------------------------------------------------
def _expect(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def selftest() -> int:
    checks = []

    # 1. Span and alignment of the two blocks (ascending: s2c, c2s, ctrl).
    _expect(C2S_ADDR - S2C_ADDR == MBOX_BYTES, "blocks must be 0x200 apart")
    _expect(CTRL_ADDR - C2S_ADDR == MBOX_BYTES, "ctrl follows c2s")
    _expect(MBOX_ADDR - CTRL_ADDR == 0x18, "ctrl is 24 bytes")
    _expect(S2C_ADDR == 0x0084FFE8, f"s2c address {S2C_ADDR:#x}")
    _expect(C2S_ADDR == 0x008501E8, f"c2s address {C2S_ADDR:#x}")
    checks.append("layout: two 0x200 blocks + 24-byte ctrl + mailbox base")

    # 2. The CMAC logical view maps onto the same physical blocks.
    def phys(logical: int) -> int:
        return DATA_BASE + (logical - LOGICAL_DATA)

    _expect(phys(CMAC_S2C_LOG) == S2C_ADDR, "s2c logical alias")
    _expect(phys(CMAC_C2S_LOG) == C2S_ADDR, "c2s logical alias")
    _expect(phys(CMAC_CTRL_LOG) == CTRL_ADDR, "ctrl logical alias")
    _expect(DATA_BASE == 0x0084B908, f"data base {DATA_BASE:#x}")
    checks.append("mapping: CMAC 0x2000xxxx == host 0x0084xxxx")

    # 3. Header size and payload capacity.
    _expect(8 + MBOX_DATA == MBOX_BYTES, "header(8) + data(504) == 0x200")
    checks.append("struct: magic/flags/wr/rd + 504-byte ring")

    # 4. Empty ring, exact-fit write, and the one-byte gap.
    t = Transport()
    t.host_init()
    _expect(t.c2s.free() == MBOX_DATA, "fresh ring is fully free")
    _expect(t.send(b"\x04" * (MBOX_DATA - 1)) == MBOX_DATA - 1,
            "503 bytes fit")
    _expect(t.c2s.free() == 1, "one byte stays reserved")
    _expect(t.send(b"\x00") == 0, "no room for one more byte")
    checks.append("capacity: 503 bytes per burst, one byte reserved")

    # 5. Wraparound keeps byte order.
    r = Ring("t", "host")
    r.wr, r.rd = 400, 400
    payload = bytes(range(200))
    _expect(r.write(payload) == 200, "wrapped write")
    _expect(r.read(200) == payload, "wrapped read returns the same bytes")
    _expect(r.wr == 96 and r.rd == 96, "offsets wrap to 0x60")
    checks.append("wraparound: split writes preserve order")

    # 6. Partial reads (the stock ISR copies byte by byte).
    r = Ring("t", "host")
    r.write(b"hello world")
    _expect(r.read(3) == b"hel", "short read 1")
    _expect(r.read(8) == b"lo world", "short read 2")
    _expect(not r.has_data(), "drained")
    checks.append("consumer: arbitrary read lengths")

    # 7. Resync drops a partial packet.
    r = Ring("t", "host")
    r.write(b"abcdef")
    r.read(2)
    r.flags |= FLAG_RESYNC
    r.resync()
    _expect(not r.has_data() and r.flags == 0, "resync clears the block")
    checks.append("flags: bit3 resync")

    # 8. Deferred write sets bit4 and succeeds after the consumer drains.
    r = Ring("t", "host")
    r.wr, r.rd = 0, 0
    _expect(r.write_deferred(b"x" * (MBOX_DATA - 2)), "fits before defer")
    pending = b"abcdef"
    _expect(not r.write_deferred(pending), "too big: deferred")
    _expect(r.flags & FLAG_TX_PENDING, "bit4 set")
    _expect(r.read(MBOX_DATA - 2) == b"x" * (MBOX_DATA - 2), "drain")
    _expect(r.write_deferred(pending), "retry succeeds")
    _expect(not (r.flags & FLAG_TX_PENDING), "bit4 cleared")
    checks.append("flags: bit4 deferred-write retry")

    # 9. Handshake.
    t = Transport()
    t.host_init()
    _expect(not t.cmac_ready(), "CMAC not ready before it writes its magic")
    t.s2c.magic = MBOX_MAGIC
    _expect(t.cmac_ready(), "CMAC ready after magic")
    checks.append("handshake: host owns 0xa55a in c2s, CMAC in s2c")

    # 10. Vendor frame round-trip.  a0 is the packet class: 0x0805 is an
    #     HCI command, a2 is the opcode (0x0C03 = Reset), len is the
    #     standard parameter length.
    reset = pack_msg(0x0805, 0, 0x0C03)
    _expect(reset == b"\x05\x05\x08\x00\x00\x03\x0c\x00\x00",
            "HCI Reset frame bytes (class 0x0805, opcode 0x0C03)")
    _expect(unpack_msg(reset) == (0x0805, 0, 0x0C03, b""), "unpack Reset")
    rand_addr = pack_msg(0x0805, 0, 0x2005, bytes(range(6)))
    _expect(msg_total_length(rand_addr) == 9 + 6, "length field")
    _expect(unpack_msg(rand_addr)[2:] == (0x2005, bytes(range(6))),
            "LE Set Random Address opcode and 6-byte payload")
    checks.append("frame: 05|a0|a1|a2|len|payload")
    checks.append("frame: class 0x0805 carries HCI opcode in a2")

    # 11. Stream splitting and fragmentation across a ring.
    acl = pack_msg(0x0801, 1, 2, b"abcd")
    evt = pack_msg(0x0807, 0, 0, b"vendor")
    joined = reset + acl + evt
    _expect(list(split_msgs(joined)) == [reset, acl, evt], "split 3 frames")
    t = Transport()
    t.host_init()
    _expect(t.send(joined) == len(joined), "host writes frames")
    got = b""
    while len(got) < len(joined):
        got += t.c2s.read(3)
    _expect(list(split_msgs(got)) == [reset, acl, evt], "frames survive ring")
    checks.append("integration: host commands travel as vendor frames")

    # 11b. CMAC -> host is H:4, not the vendor envelope.
    evt_h4 = pack_h4_event(0x0E, b"\x01\x03\x0c\x00")
    acl_h4 = pack_h4_acl(0x0001, b"abcd")
    joined = evt_h4 + acl_h4
    _expect(list(split_h4(joined)) == [evt_h4, acl_h4], "split H:4 stream")
    _expect(evt_h4 == b"\x04\x0e\x04\x01\x03\x0c\x00",
            "H:4 Command Complete bytes")
    try:
        unpack_msg(evt_h4)
    except ValueError:
        pass
    else:
        raise AssertionError("vendor unpack accepted an H:4 event")
    checks.append("frame: CMAC -> host is H:4 (event/ACL)")
    checks.append("frame: vendor envelope is host -> CMAC only")

    # 12. Reject a wrong type byte.
    try:
        unpack_msg(b"\x01\x03\x0c\x00")
    except ValueError:
        pass
    else:
        raise AssertionError("accepted H:4 type")
    checks.append("frame: H:4 type 0x01 is rejected")

    # 13. Boot / configuration block.
    _expect(len(PARAM_DEFAULT) == IMG_PARAM_SIZE, "param block is 40 bytes")
    _expect(all(off + width <= IMG_PARAM_SIZE
                for off, width, _ in PARAM_WRITES), "param writes in bounds")
    _expect(BUSY_RESET_ALL == sum(3 << n for n in range(0, 32, 2)),
            "BUSY reset writes 3 into every 2-bit field")
    _expect(((0xF0 & ~CLK_RADIO_MASK) | CLK_RADIO_SET) == 0xF4,
            "CLK_RADIO rmw sets enable bits and clears div/select")
    seed_word = CTRL_ADDR + 0x10
    _expect(seed_word == CTRL_ADDR + 4 * 4, "seed is word 4 of the 24-byte ctrl")
    blk = apply_param_writes({0x02: 0x1234, 0x40: 0x5678, 0x41: 0x9A,
                              0x42: 0xBC, 0x43: 0xDEF0, 0x44: 0x1122})
    _expect(struct.unpack_from("<H", blk, 0x0A)[0] == 0x1234, "cal 0x02")
    _expect(struct.unpack_from("<H", blk, 0x12)[0] == 0x5678, "cal 0x40")
    _expect(blk[0x14] == 0x9A and blk[0x15] == 0xBC, "cal 0x41/0x42")
    _expect(struct.unpack_from("<H", blk, 0x16)[0] == 0xDEF0, "cal 0x43")
    _expect(struct.unpack_from("<H", blk, 0x18)[0] == 0x1122, "cal 0x44")
    steps = boot_steps(0xDEADBEEF)
    _expect(steps[0][1] == REG_BUSY_RESET, "boot starts by releasing BUSY")
    _expect(any(s[0] == "wait_eq" for s in steps), "boot waits for SHARED_BASE")
    _expect(any(s[0] == "param" for s in steps), "boot patches the param block")
    _expect(steps[-1][0] == "flag" and steps[-1][2] == 0,
            "boot clears the param flag last")
    checks.append("boot: BUSY reset, clock enable, CMI regs, param block, seed")

    for c in checks:
        print(f"  PASS: {c}")
    print("all CMI transport model checks passed")
    return 0


# ---------------------------------------------------------------------------
# Evidence check against the stock payload and the CMAC image
# ---------------------------------------------------------------------------
def verify(payload_path: str, cmac_path: str | None) -> int:
    data = open(payload_path, "rb").read()
    ok = True

    def literal(blob: bytes, addr: int, value: int, what: str) -> None:
        nonlocal ok
        got = struct.unpack_from("<I", blob, addr)[0]
        good = got == value
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {what:22s} [0x{addr:06x}] = "
              f"0x{got:08x} (want 0x{value:08x})")

    print("stock payload literals:")
    literal(data, 0x140A80, 0x0015260C, "CMAC image source")
    literal(data, 0x140A7C, IMAGE_SIZE, "CMAC image length")
    literal(data, 0x140EF0, C2S_LITERAL, "c2s block")
    literal(data, 0x140EF4, C2S_LITERAL + 2, "c2s +2")
    literal(data, 0x140EFC, C2S_LITERAL + 4, "c2s +4")
    literal(data, 0x140F00, C2S_LITERAL + 6, "c2s +6")
    literal(data, 0x140F04, C2S_LITERAL + 8, "c2s data")
    literal(data, 0x140F08, S2C_LITERAL, "s2c block")
    literal(data, 0x140F0C, S2C_LITERAL + 2, "s2c +2")
    literal(data, 0x140F10, S2C_LITERAL + 4, "s2c +4")
    literal(data, 0x140F14, S2C_LITERAL + 6, "s2c +6")
    literal(data, 0x140F18, S2C_LITERAL + 8, "s2c data")
    literal(data, 0x140A98, CTRL_LITERAL, "ctrl block")
    literal(data, 0x140A94, 0x20007D4C, "mailbox global")
    literal(data, 0x140A68, REG_BUSY_RESET, "busy-reset register")
    literal(data, 0x140A60, REG_CLK_RADIO, "clock-radio register")
    literal(data, 0x16DAFC, 0x20002F1D, "seed function (SRAM veneer)")
    literal(data, 0x22C8E8, REG_TRNG, "TRNG data register")

    # TX wrapper: movs r0,#5 at 0x1410fa, then adds r2,#8 / uxth / b 0x141290.
    good = data[0x1410FA:0x1410FC] == b"\x05\x20"
    ok &= good
    print(f"  {'ok  ' if good else 'FAIL'} {'TX type=5 @0x1410fa':22s} "
          f"{data[0x1410FA:0x1410FC].hex()}")

    magic = struct.pack("<H", MBOX_MAGIC)
    hits = []
    i = data.find(magic)
    while i != -1:
        hits.append(i)
        i = data.find(magic, i + 1)
    good = len(hits) > 0
    ok &= good
    print(f"  {'ok  ' if good else 'FAIL'} {'magic 0xa55a':22s} {len(hits)} "
          f"hit(s) in the payload")

    if cmac_path:
        cmac = open(cmac_path, "rb").read()
        print("CMAC image literals:")
        literal(cmac, 0x1269C, 0x50050000, "CMI register base")
        literal(cmac, 0x2028, 0x20003210, "host ops table pointer")
        literal(cmac, 0x15248, 0x0000B9E7, "read request 0xb9e6")
        literal(cmac, 0x784, 0x00015248, "ops table address")
        literal(cmac, 0xE140, IMG_PARAM_OFF, "param block literal")
        literal(cmac, 0x7A8, 0x20004AF8, "logical data base")
        good = cmac[IMG_PARAM_OFF:IMG_PARAM_OFF + IMG_PARAM_SIZE] == PARAM_DEFAULT
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {'CMAC param block':22s} "
              f"[image+0x{IMG_PARAM_OFF:05x}] {PARAM_DEFAULT.hex()}")
        literal(cmac, 0x164CC, 0x00016508, ".data source")
        literal(cmac, 0x164D0, 0x20000000, ".data dest")
        literal(cmac, 0x164D4, 0x000000E4, ".data length")
        literal(cmac, 0x164F8, CMAC_CTRL_LOG, "ctrl zero-init entry")
        literal(cmac, 0x164FC, 0x00000018, "ctrl length (24)")
        literal(cmac, 0x16500, CMAC_S2C_LOG, "ring zero-init entry")
        literal(cmac, 0x16504, 0x00000400, "both rings (2 x 0x200)")
        hits = []
        i = cmac.find(magic)
        while i != -1:
            hits.append(i)
            i = cmac.find(magic, i + 1)
        good = len(hits) > 0
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {'magic 0xa55a':22s} {len(hits)} "
              f"hit(s) in the CMAC image")

    print("model constants:")
    print(f"  code base  0x{CODE_BASE:08x}")
    print(f"  data base  0x{DATA_BASE:08x}  (code + 0x{DATA_OFF:05x})")
    print(f"  c2s        0x{C2S_ADDR:08x}  (CMAC 0x{CMAC_C2S_LOG:08x})")
    print(f"  s2c        0x{S2C_ADDR:08x}  (CMAC 0x{CMAC_S2C_LOG:08x})")
    print(f"  ctrl       0x{CTRL_ADDR:08x}  (CMAC 0x{CMAC_CTRL_LOG:08x})")
    print(f"  mailbox    0x{MBOX_ADDR:08x}  (image+0x{MBOX_OFF:05x})")
    print("verify:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def default_paths():
    here = os.path.dirname(os.path.abspath(__file__))
    official = "/tmp/opencode/official/PANGU_L_1.0.6.20.fw"
    payload = "/tmp/opencode/payload.bin"
    cmac = "/tmp/opencode/cmac_v1.0.0.bin"
    if not os.path.exists(payload) and os.path.exists(official):
        # The payload starts at file offset 0x400 in the official image.
        with open(official, "rb") as f:
            f.seek(0x400)
            open("/tmp/opencode/payload.bin", "wb").write(f.read())
    return payload, cmac


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true", help="run the model tests")
    ap.add_argument("--verify", action="store_true",
                    help="check the model against the stock payload")
    ap.add_argument("--payload", help="payload.bin (default: /tmp/opencode)")
    ap.add_argument("--cmac", help="cmac_v1.0.0.bin (default: /tmp/opencode)")
    args = ap.parse_args(argv)

    if not args.verify:
        return selftest()

    payload, cmac = default_paths()
    payload = args.payload or payload
    cmac = args.cmac or cmac
    if not os.path.exists(payload):
        print(f"missing payload: {payload}", file=sys.stderr)
        return 2
    return verify(payload, cmac if os.path.exists(cmac) else None)


if __name__ == "__main__":
    sys.exit(main())

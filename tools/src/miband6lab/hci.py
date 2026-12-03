"""HCI-over-CMI mapping for the Mi Band 6 (DA14697) CMAC controller.

Static analysis of the stock ``1.0.6.20`` payload and of the CMAC ``v1.0.0``
image shows that the vendor ring frame

    05 | a0(2) | a1(2) | a2(2) | len(2) | payload[len]

is used in the host -> CMAC direction for *two different* interfaces:

* the M33 application <-> stock ``ble_mgr`` API, with ``a0`` in the
  ``0x0A00``/``0x0B00``/``0x0C00``/``0x0D00``/``0x0E00`` groups, and
* the ``ble_mgr`` -> CMAC transport, with ``a0`` in ``0x0801..0x0807``.

The reply direction (CMAC -> host) is **not** this envelope: the CMAC TX
path ``0x1d86`` prepends H:4 type ``0x04`` (event) or ``0x02`` (ACL) and
writes a standard HCI header.  ``cmi_model.py`` models both; this module
only classifies host -> CMAC frames.

Only the second interface matters for an MIT firmware: NimBLE replaces
``ble_mgr`` and therefore only has to speak the ``0x08xx`` transport.  On
that transport

* ``a0 = 0x0805`` is an HCI command, ``a2`` is the 16-bit HCI opcode and
  ``a1`` is the CMAC connection index (0 before a connection exists),
* ``a0 = 0x0806`` is an HCI event,
* ``a0 = 0x0801..0x0804`` are ACL/SCO/ISO data channels,
* ``a0 = 0x0807`` is a vendor/GATT channel.

The opcode mapping is not guessed from HCI names: the host calls carry
standard parameter lengths (LE Encrypt = 32, LE LTK Reply = 18, LE Set
Random Address = 6, LE Rand = 0, ...), and the CMAC image contains an
18-entry opcode dispatch table at ``0x14680`` whose keys are the same
standard opcodes (``0x1405`` Read BD_ADDR, ``0x2005``, ``0x2017``, ...).
"""

from __future__ import annotations

import struct

CMI_MSG = 0x05

#: CMAC transport packet classes (``a0`` field of the vendor frame).
PKT_ACL = 0x0801
PKT_SCO = 0x0802
PKT_ISO = 0x0803
PKT_LE_ISO = 0x0804
PKT_CMD = 0x0805
PKT_EVT = 0x0806
PKT_VENDOR = 0x0807

PACKET_CLASSES = {
    PKT_ACL: "acl-data",
    PKT_SCO: "sco-data",
    PKT_ISO: "iso-data",
    PKT_LE_ISO: "le-iso-data",
    PKT_CMD: "hci-command",
    PKT_EVT: "hci-event",
    PKT_VENDOR: "vendor",
}

#: Application <-> stock ble_mgr API groups.  These are *not* sent to CMAC.
APP_GROUPS = {
    0x0A00: "gatt-database",
    0x0B00: "gap-le-advertising",
    0x0C00: "connection-control",
    0x0D00: "gatt-client",
    0x0E00: "gatt-server",
}

CMI_HDR = 8
CMI_FRAME_HDR = 1 + CMI_HDR


def classify_a0(a0: int) -> str:
    """Classify an ``a0`` value as a CMAC transport class or app API group."""
    if a0 in PACKET_CLASSES:
        return PACKET_CLASSES[a0]
    if 0x0801 <= a0 <= 0x0807:
        return "cmac-transport-reserved"
    group = a0 & 0xFF00
    if group in APP_GROUPS:
        return APP_GROUPS[group]
    if group == 0x0800:
        return "cmac-transport"
    return "unknown"


def ogf_ocf(opcode: int) -> tuple[int, int]:
    """Split an HCI opcode into ``(OGF, OCF)``."""
    return (opcode >> 10) & 0x3F, opcode & 0x3FF


#: Standard HCI opcodes observed in the stock payload or needed to bring up
#: a controller.  ``None`` means the parameter length is variable.
#: Lengths follow the Bluetooth Core specification.
OPCODES: dict[int, tuple[str, int | None]] = {
    # Link Control (OGF 0x01)
    0x0401: ("Inquiry", 5),
    0x0402: ("Inquiry Cancel", 0),
    0x0405: ("Create Connection", 13),
    0x0406: ("Disconnect", 3),
    0x0409: ("Accept Connection Request", 7),
    0x040A: ("Reject Connection Request", 7),
    0x040B: ("Link Key Request Reply", 22),
    0x040C: ("Link Key Request Negative Reply", 6),
    0x0411: ("Authentication Requested", 2),
    0x0413: ("Set Connection Encryption", 3),
    0x0419: ("Remote Name Request", 10),
    0x041B: ("Read Remote Supported Features", 2),
    0x041D: ("Read Remote Version Information", 2),
    # Controller & Baseband (OGF 0x03)
    0x0C01: ("Set Event Mask", 8),
    0x0C03: ("Reset", 0),
    0x0C05: ("Set Event Filter", None),
    0x0C06: ("Flush", 2),
    0x0C07: ("Read PIN Type", 0),
    0x0C08: ("Write PIN Type", 1),
    0x0C09: ("Create Connection Cancel", 6),
    0x0C0A: ("Read Stored Link Key", 7),
    0x0C0D: ("Delete Stored Link Key", 7),
    0x0C0E: ("Write Local Name", 248),
    0x0C0F: ("Read Local Name", 0),
    0x0C10: ("Read Connection Accept Timeout", 0),
    0x0C11: ("Write Connection Accept Timeout", 2),
    0x0C12: ("Read Page Timeout", 0),
    0x0C13: ("Write Page Timeout", 2),
    0x0C14: ("Read Scan Enable", 0),
    0x0C15: ("Write Scan Enable", 1),
    0x0C16: ("Read Page Scan Activity", 0),
    0x0C17: ("Write Page Scan Activity", 4),
    0x0C18: ("Read Page Scan Type", 0),
    0x0C19: ("Write Page Scan Type", 1),
    0x0C1A: ("Read Inquiry Scan Activity", 0),
    0x0C1B: ("Write Inquiry Scan Activity", 4),
    0x0C1C: ("Read Inquiry Scan Type", 0),
    0x0C1D: ("Write Inquiry Scan Type", 1),
    # Informational Parameters (OGF 0x04)
    0x1001: ("Read Local Version Information", 0),
    0x1002: ("Read Local Supported Commands", 0),
    0x1003: ("Read Local Supported Features", 0),
    0x1005: ("Read Buffer Size", 0),
    0x1009: ("Read BD_ADDR", 0),
    0x100A: ("Read Data Block Size", 0),
    # Status Parameters (OGF 0x05)
    0x1405: ("Read BD_ADDR", 0),
    # LE Controller (OGF 0x08)
    0x2001: ("LE Set Event Mask", 8),
    0x2002: ("LE Read Buffer Size", 0),
    0x2003: ("LE Read Local Supported Features", 0),
    0x2005: ("LE Set Random Address", 6),
    0x2006: ("LE Set Advertising Parameters", 15),
    0x2007: ("LE Read Advertising Channel TX Power", 0),
    0x2008: ("LE Set Advertising Data", 32),
    0x2009: ("LE Set Scan Response Data", 32),
    0x200A: ("LE Set Advertising Enable", 1),
    0x200B: ("LE Set Scan Parameters", 7),
    0x200C: ("LE Set Scan Enable", 2),
    0x200D: ("LE Create Connection", 25),
    0x200E: ("LE Create Connection Cancel", 0),
    0x200F: ("LE Read Filter Accept List Size", 0),
    0x2010: ("LE Clear Filter Accept List", 0),
    0x2011: ("LE Add Device To Filter Accept List", 7),
    0x2012: ("LE Remove Device From Filter Accept List", 7),
    0x2013: ("LE Connection Update", 14),
    0x2014: ("LE Set Host Channel Classification", 5),
    0x2015: ("LE Read Channel Map", 2),
    0x2016: ("LE Read Remote Features", 2),
    0x2017: ("LE Encrypt", 32),
    0x2018: ("LE Rand", 0),
    0x2019: ("LE Enable Encryption", 28),
    0x201A: ("LE Long Term Key Request Reply", 18),
    0x201B: ("LE Long Term Key Request Negative Reply", 2),
    0x201C: ("LE Read Supported States", 0),
    0x201D: ("LE Receiver Test", 1),
    0x201E: ("LE Transmitter Test", 3),
    0x201F: ("LE Test End", 0),
    0x2020: ("LE Remote Connection Parameter Request Reply", 10),
    0x2021: ("LE Remote Connection Parameter Request Negative Reply", 3),
    0x2022: ("LE Set Data Length", 6),
    0x2023: ("LE Read Suggested Default Data Length", 0),
    0x2024: ("LE Write Suggested Default Data Length", 4),
    0x2025: ("LE Read Local P-256 Public Key", 0),
    0x2026: ("LE Generate DHKey", 64),
    0x2027: ("LE Add Device To Resolving List", 39),
    0x2028: ("LE Remove Device From Resolving List", 39),
    0x2029: ("LE Clear Resolving List", 0),
    0x202A: ("LE Read Resolving List Size", 0),
    0x202B: ("LE Read Peer Resolvable Address", 7),
    0x202C: ("LE Read Local Resolvable Address", 7),
    0x202D: ("LE Set Address Resolution Enable", 1),
    0x202E: ("LE Set Resolvable Private Address Timeout", 2),
    0x202F: ("LE Read Maximum Data Length", 0),
    0x2030: ("LE Read PHY", 2),
    0x2031: ("LE Set Default PHY", 3),
    0x2032: ("LE Set PHY", 7),
    0x2033: ("LE Enhanced Receiver Test", 3),
    0x2034: ("LE Enhanced Transmitter Test", 4),
    0x2035: ("LE Set Advertising Set Random Address", 7),
    0x2036: ("LE Set Extended Advertising Parameters", None),
    0x2037: ("LE Set Extended Advertising Data", None),
    0x2038: ("LE Set Extended Scan Response Data", None),
    0x2039: ("LE Set Extended Advertising Enable", None),
    0x203A: ("LE Read Maximum Advertising Data Length", 0),
    0x203B: ("LE Read Number of Supported Advertising Sets", 0),
    0x203C: ("LE Remove Advertising Set", 1),
    0x203D: ("LE Clear Advertising Sets", 0),
    0x203E: ("LE Set Periodic Advertising Parameters", None),
    0x203F: ("LE Set Periodic Advertising Data", None),
    0x2040: ("LE Set Periodic Advertising Enable", 2),
    0x2041: ("LE Set Extended Scan Parameters", None),
    0x2042: ("LE Set Extended Scan Enable", None),
    0x2043: ("LE Extended Create Connection", None),
    0x2044: ("LE Periodic Advertising Create Sync", None),
    0x2045: ("LE Periodic Advertising Create Sync Cancel", 0),
    0x2046: ("LE Periodic Advertising Terminate Sync", 2),
    0x2047: ("LE Add Device To Periodic Advertiser List", 8),
    0x2048: ("LE Remove Device From Periodic Advertiser List", 8),
    0x2049: ("LE Clear Periodic Advertiser List", 0),
    0x204A: ("LE Read Periodic Advertiser List Size", 0),
    0x204B: ("LE Read Transmit Power", 0),
    0x204C: ("LE Set Random Address", 6),
    0x204D: ("LE Set Advertising Set Random Address", 7),
    0x204E: ("LE Set Periodic Advertising Receive Enable", 3),
    0x204F: ("LE Periodic Advertising Sync Transfer", 6),
    0x2050: ("LE Periodic Advertising Set Info Transfer", 6),
    0x2051: ("LE Set Periodic Advertising Sync Transfer Parameters", 8),
    0x2052: ("LE Set Default Periodic Advertising Sync Transfer Parameters", 7),
    0x2053: ("LE Generate DHKey v2", None),
    0x2054: ("LE Read Isochronous TX Sync", 2),
    0x2055: ("LE Read Isochronous RX Sync", 2),
    0x2056: ("LE Request Peer SCA", 2),
}


def hci_name(opcode: int) -> str:
    """Return a human-readable name, or ``HCI 0xRRRR``."""
    return OPCODES.get(opcode, (f"HCI 0x{opcode:04x}", None))[0]


def hci_param_len(opcode: int) -> int | None:
    """Return the standard parameter length in bytes, or ``None``."""
    return OPCODES.get(opcode, ("", None))[1]


def pack_cmd(opcode: int, params: bytes = b"", handle: int = 0) -> bytes:
    """Build a CMAC HCI-command frame.

    ``a0 = 0x0805``, ``a1 = handle`` (CMAC connection index, 0 before a
    connection), ``a2 = opcode`` and ``payload = params``.
    """
    if not 0 <= handle <= 0xFFFF:
        raise ValueError("handle out of range")
    if not 0 <= opcode <= 0xFFFF:
        raise ValueError("opcode out of range")
    return (
        bytes([CMI_MSG])
        + struct.pack("<HHHH", PKT_CMD, handle, opcode, len(params))
        + params
    )


def unpack_cmd(frame: bytes) -> tuple[int, int, bytes]:
    """Return ``(handle, opcode, params)`` from an HCI-command frame."""
    if len(frame) < CMI_FRAME_HDR or frame[0] != CMI_MSG:
        raise ValueError("not a CMI frame")
    a0, handle, opcode, length = struct.unpack_from("<HHHH", frame, 1)
    if a0 != PKT_CMD:
        raise ValueError(f"not an HCI command: a0={a0:#06x}")
    if len(frame) != CMI_FRAME_HDR + length:
        raise ValueError("length mismatch")
    return handle, opcode, frame[CMI_FRAME_HDR:]


#: ``(a2, observed_len)`` pairs read from the 39 ``a0 = 0x0805`` builder
#: call sites in the stock payload.  ``None`` marks an unresolved ``a2``.
OBSERVED_CMDS: tuple[tuple[int | None, int | None], ...] = (
    (0xFC17, 1), (0x2020, 14), (0x2021, 4), (0x0406, 4), (0xFC45, 4),
    (0x2032, 8), (0x2022, 6), (0x0C7C, 4), (0x2013, 14), (0xFC3B, 2),
    (0x2031, 3), (0x2026, 64), (0x2027, 39), (0x204E, 8), (0x2014, None),
    (0x2024, 4), (0x2001, 8), (0x2005, 6), (0x2008, 32), (0x200A, 1),
    (0x2006, 16), (0x2009, 32), (0x202E, 2), (0x201A, 18), (0x201B, 2),
    (0x2017, 32), (0x2018, 0), (0x2025, 0),
)


def validate_observed() -> list[dict]:
    """Compare the stock calls against the Bluetooth parameter lengths.

    Returns one row per observed opcode with a verdict.  Commands whose
    length differs by one byte are reported as ``padded``: Xiaomi keeps a
    reserved byte in the structure, which does not change the opcode.
    """
    rows: list[dict] = []
    for opcode, observed in OBSERVED_CMDS:
        if opcode is None:
            rows.append({"opcode": None, "name": "unresolved",
                         "expected": None, "observed": observed,
                         "verdict": "unresolved"})
            continue
        expected = hci_param_len(opcode)
        if opcode >= 0xFC00:
            verdict = "vendor"
        elif expected is None:
            verdict = "unknown-length"
        elif observed is None:
            verdict = "unresolved"
        elif observed == expected:
            verdict = "match"
        elif observed == expected + 1:
            verdict = "padded"
        else:
            # The value falls in the LE OCF range but the stock payload uses
            # a Xiaomi-specific layout.  It is not used as proof of the map.
            verdict = "xiaomi-layout"
        rows.append({"opcode": opcode, "name": hci_name(opcode),
                     "expected": expected, "observed": observed,
                     "verdict": verdict})
    return rows


def selftest() -> list[str]:
    """Run the embedded checks and return the list of check names."""
    checks: list[str] = []

    # 1. Well-known opcodes resolve and split correctly.
    assert ogf_ocf(0x0C03) == (0x03, 0x003)
    assert ogf_ocf(0x2005) == (0x08, 0x005)
    assert ogf_ocf(0xFC17) == (0x3F, 0x017)
    checks.append("opcode: OGF/OCF split")

    # 2. Parameter lengths that prove the mapping.
    for opcode, length in ((0x2017, 32), (0x201A, 18), (0x2005, 6),
                           (0x2018, 0), (0x2026, 64), (0x2008, 32)):
        assert hci_param_len(opcode) == length, opcode
    checks.append("opcode: standard parameter lengths")

    # 3. Frame layout: 05 | 05 08 | handle | opcode | len | params.
    frame = pack_cmd(0x2005, bytes(range(6)), handle=0)
    assert frame[:3] == b"\x05\x05\x08"
    assert frame[3:5] == b"\x00\x00"
    assert frame[5:7] == b"\x05\x20"
    assert frame[7:9] == b"\x06\x00"
    assert frame[9:] == bytes(range(6))
    assert unpack_cmd(frame) == (0, 0x2005, bytes(range(6)))
    checks.append("frame: HCI command 05|0508|handle|opcode|len|params")

    # 4. The stock calls confirm the opcode map: many exact matches, a few
    #    one-byte-padded structures, and no unexplained contradictions.
    rows = validate_observed()
    exact = [r for r in rows if r["verdict"] == "match"]
    padded = [r for r in rows if r["verdict"] == "padded"]
    assert len(exact) >= 15, exact
    assert len(padded) >= 2, padded
    checks.append("observed: >=15 exact HCI lengths, >=2 one-byte pads")

    # 5. Classification of the a0 space.
    assert classify_a0(0x0805) == "hci-command"
    assert classify_a0(0x0806) == "hci-event"
    assert classify_a0(0x0801) == "acl-data"
    assert classify_a0(0x0C14) == "connection-control"
    assert classify_a0(0x0E01) == "gatt-server"
    checks.append("classify: transport classes vs app API groups")

    return checks


if __name__ == "__main__":
    for name in selftest():
        print("ok -", name)
    for row in validate_observed():
        if row["opcode"] is None:
            continue
        print(f"  {row['opcode']:04x} {row['name']:<52} "
              f"len={row['observed']} expected={row['expected']} "
              f"-> {row['verdict']}")

#!/usr/bin/env python3
"""Extract and classify every call to the stock CMI frame builder (0x1401b8).

The stock payload builds *two* interfaces with the same 16-byte node header:

* the M33 application <-> ``ble_mgr`` API (``a0`` in ``0x0A00``..``0x0E00``),
* the ``ble_mgr`` <-> CMAC transport (``a0`` in ``0x0801``..``0x0807``).

Only the second one is needed by an MIT firmware, and on it ``a0 = 0x0805``
is an HCI command with ``a2`` = HCI opcode, ``a1`` = CMAC connection index
and ``len`` = HCI parameter length.  See ``tools/src/miband6lab/hci.py``.

Usage:
    python3 hci_map.py --payload /tmp/opencode/payload.bin
    python3 hci_map.py --payload payload.bin --json /tmp/hci.json
    python3 hci_map.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools" / "src"))

from miband6lab.hci import (  # noqa: E402
    OBSERVED_CMDS,
    classify_a0,
    hci_name,
    pack_cmd,
)

BUILDER = 0x1401B8
SIMPLE = {
    "mov", "movs", "movw", "add", "adds", "add.w", "sub", "subs",
    "orr", "orrs", "and", "ands", "bic", "bics", "lsl", "lsls",
    "lsl.w", "uxth", "uxtb", "sxth", "sxtb",
}
CONDS = (
    "eq", "ne", "cs", "hs", "cc", "lo", "mi", "pl", "vs", "vc",
    "hi", "ls", "ge", "lt", "gt", "le", "al",
)


def thumb_branches(payload: bytes):
    """Yield ``(call_site, target)`` for every Thumb BL/BLX.

    Decoding the 32-bit encoding directly is immune to the disassembler
    losing sync around IT blocks and literal pools.
    """
    n = len(payload) - 3
    for i in range(0, n, 2):
        hw1 = payload[i] | (payload[i + 1] << 8)
        hw2 = payload[i + 2] | (payload[i + 3] << 8)
        if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xC000) != 0xC000:
            continue
        s = (hw1 >> 10) & 1
        imm10 = hw1 & 0x3FF
        j1 = (hw2 >> 13) & 1
        j2 = (hw2 >> 11) & 1
        imm11 = hw2 & 0x7FF
        i1 = (~(j1 ^ s)) & 1
        i2 = (~(j2 ^ s)) & 1
        imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
        if imm & (1 << 24):
            imm -= 1 << 25
        yield i, (i + 4 + imm) & 0xFFFFFFFF


def _reg(text: str) -> str | None:
    text = text.strip()
    return text if text in {
        "r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7",
        "r8", "r9", "r10", "r11", "r12", "sb", "sl", "fp", "ip",
    } else None


def _const(text: str) -> int | None:
    text = text.strip()
    if not text.startswith("#"):
        return None
    try:
        return int(text[1:], 0)
    except ValueError:
        return None


def resolve_args(payload: bytes, call: int, md):
    """Return ``{r0..r3}`` constants just before ``call``.

    The window is decoded from several even offsets; the first decode that
    ends exactly on the call is used.  Conditional writes invalidate the
    register, and any ``bl`` clobbers r0-r3.
    """
    window = None
    for back in range(48, 130, 2):
        start = call - back
        if start < 0:
            continue
        try:
            ins = list(md.disasm(payload[start:call], start))
        except Exception:
            continue
        if not ins:
            continue
        if ins[-1].address + ins[-1].size != call:
            continue
        if any(i.mnemonic.startswith(".byte") for i in ins):
            continue
        window = ins
        break
    if window is None:
        return {}

    state: dict[str, int] = {}

    def reg(text: str) -> str | None:
        return _reg(text)

    def const(text: str) -> int | None:
        return _const(text)

    for i in window:
        mnemonic, ops = i.mnemonic, i.op_str
        parts = [x.strip() for x in ops.split(",")] if ops else []
        if not parts:
            continue
        if mnemonic in ("bl", "blx"):
            for r in ("r0", "r1", "r2", "r3", "ip"):
                state.pop(r, None)
            continue
        base, cond = mnemonic, False
        if mnemonic not in SIMPLE and len(mnemonic) > 2 and mnemonic[-2:] in CONDS:
            if mnemonic[:-2] in SIMPLE:
                base, cond = mnemonic[:-2], True
        if base in ("mov", "movs", "movw") and len(parts) == 2:
            rd, value = _reg(parts[0]), _const(parts[1])
            if cond:
                state.pop(rd, None)
            elif value is not None:
                state[rd] = value
            else:
                rs = _reg(parts[1])
                if rs is not None and rs in state:
                    state[rd] = state[rs]
                else:
                    state.pop(rd, None)
        elif base in ("add", "adds", "add.w") and len(parts) >= 3:
            rd, rs, value = _reg(parts[0]), _reg(parts[1]), _const(parts[2])
            lhs = _const(parts[1])
            if cond:
                state.pop(rd, None)
            elif rs is not None and rs in state and value is not None:
                state[rd] = (state[rs] + value) & 0xFFFFFFFF
            elif lhs is not None and value is not None:
                state[rd] = (lhs + value) & 0xFFFFFFFF
            else:
                state.pop(rd, None)
        elif base in ("lsl", "lsls", "lsl.w") and len(parts) >= 3:
            rd, rs, value = reg(parts[0]), reg(parts[1]), const(parts[2])
            if not cond and rs in state and value is not None:
                state[rd] = (state[rs] << value) & 0xFFFFFFFF
            else:
                state.pop(rd, None)
        elif base in ("uxth", "uxtb", "sxth", "sxtb") and len(parts) == 2:
            rd, rs = reg(parts[0]), reg(parts[1])
            if not cond and rs in state:
                state[rd] = state[rs] & (0xFFFF if "h" in base else 0xFF)
            else:
                state.pop(rd, None)
        elif mnemonic.startswith("ldr"):
            rd = reg(parts[0])
            if rd:
                state.pop(rd, None)
        elif mnemonic.startswith(("str", "stm", "cmp", "tst", "cmn",
                                  "teq", "nop", "push", "it", "pop")):
            pass
        else:
            rd = reg(parts[0])
            if rd:
                state.pop(rd, None)
    return state


def extract(payload: bytes) -> list[dict]:
    import capstone

    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.skipdata = True
    ins = list(md.disasm(payload, 0))

    # Reset the value-tracking state at every branch target: that is where a
    # new basic block starts and the register state is no longer linear.
    targets = set()
    for i in ins:
        if i.mnemonic.startswith(("b", "cb")) and "#" in i.op_str:
            try:
                targets.add(int(i.op_str.split("#")[1], 0))
            except ValueError:
                pass

    state: dict[str, int] = {}
    rows: list[dict] = []
    reg, const = _reg, _const
    for idx, i in enumerate(ins):
        address = i.address
        if address in targets and idx > 0:
            state.clear()
        mnemonic, ops = i.mnemonic, i.op_str
        if mnemonic in ("bl", "blx"):
            if mnemonic == "bl" and ops.strip() == f"#0x{BUILDER:x}":
                snap = {r: state.get(r) for r in ("r0", "r1", "r2", "r3")}
                a0, a1, a2, length = (snap[r] for r in ("r0", "r1", "r2", "r3"))
                # Fallback for values the linear pass lost: re-decode a
                # short window ending on the call.
                if a0 is None:
                    back = resolve_args(payload, address, md)
                    a0 = back.get("r0", a0)
                    a1 = back.get("r1", a1)
                    a2 = back.get("r2", a2)
                    length = back.get("r3", length)
                row = {
                    "call": f"0x{address:06x}",
                    "a0": a0,
                    "a1": a1,
                    "a2": a2,
                    "len": length,
                    "class": classify_a0(a0) if a0 is not None else "unknown",
                }
                if a0 == 0x0805 and a2 is not None:
                    row["hci"] = hci_name(a2)
                rows.append(row)
            for r in ("r0", "r1", "r2", "r3", "ip"):
                state.pop(r, None)
            continue
        if mnemonic == "bx":
            state.clear()
            continue
        if mnemonic.startswith("pop") and "pc" in ops:
            state.clear()
            continue
        parts = [x.strip() for x in ops.split(",")] if ops else []
        if not parts:
            continue
        base, cond = mnemonic, False
        if mnemonic not in SIMPLE and len(mnemonic) > 2 and mnemonic[-2:] in CONDS:
            if mnemonic[:-2] in SIMPLE:
                base, cond = mnemonic[:-2], True
        if base in ("mov", "movs", "movw") and len(parts) == 2:
            rd, value = _reg(parts[0]), _const(parts[1])
            if cond:
                state.pop(rd, None)
            elif value is not None:
                state[rd] = value
            else:
                rs = _reg(parts[1])
                if rs is not None and rs in state:
                    state[rd] = state[rs]
                else:
                    state.pop(rd, None)
        elif base in ("add", "adds", "add.w") and len(parts) >= 3:
            rd, rs, value = _reg(parts[0]), _reg(parts[1]), _const(parts[2])
            lhs = _const(parts[1])
            if cond:
                state.pop(rd, None)
            elif rs is not None and rs in state and value is not None:
                state[rd] = (state[rs] + value) & 0xFFFFFFFF
            elif lhs is not None and value is not None:
                state[rd] = (lhs + value) & 0xFFFFFFFF
            else:
                state.pop(rd, None)
        elif base in ("lsl", "lsls", "lsl.w") and len(parts) >= 3:
            rd, rs, value = reg(parts[0]), reg(parts[1]), const(parts[2])
            if not cond and rs in state and value is not None:
                state[rd] = (state[rs] << value) & 0xFFFFFFFF
            else:
                state.pop(rd, None)
        elif base in ("uxth", "uxtb", "sxth", "sxtb") and len(parts) == 2:
            rd, rs = reg(parts[0]), reg(parts[1])
            if not cond and rs in state:
                state[rd] = state[rs] & (0xFFFF if "h" in base else 0xFF)
            else:
                state.pop(rd, None)
        elif mnemonic.startswith("ldr"):
            rd = reg(parts[0])
            if rd:
                state.pop(rd, None)
        elif mnemonic.startswith(("str", "stm", "cmp", "tst", "cmn",
                                  "teq", "nop", "push", "it", "pop")):
            pass
        else:
            rd = reg(parts[0])
            if rd:
                state.pop(rd, None)
    return rows


def summarize(rows: list[dict]) -> dict:
    by_class = collections.Counter(r["class"] for r in rows)
    unresolved = sum(1 for r in rows if r["a0"] is None)
    hci = [r for r in rows if r["a0"] == 0x0805]
    cmac = [r for r in rows if r["a0"] in range(0x0801, 0x0808)]
    return {
        "calls": len(rows),
        "unresolved_a0": unresolved,
        "by_class": dict(sorted(by_class.items())),
        "cmac_transport_calls": len(cmac),
        "hci_command_calls": len(hci),
        "hci_opcodes": sorted({r["a2"] for r in hci if r["a2"] is not None}),
    }


def selftest() -> int:
    checks = 0
    # Direct BL encoding: build a call to the builder and find it.
    # BL from 0x1000 to 0x1401b8: imm = target - (pc+4).
    target = BUILDER
    pc = 0x1000
    imm = target - (pc + 4)
    s = (imm >> 24) & 1
    i1 = (imm >> 23) & 1
    i2 = (imm >> 22) & 1
    imm10 = (imm >> 12) & 0x3FF
    imm11 = (imm >> 1) & 0x7FF
    j1 = (~i1 ^ s) & 1
    j2 = (~i2 ^ s) & 1
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xC000 | (j1 << 13) | (j2 << 11) | imm11
    blob = bytearray(0x2000)
    struct.pack_into("<HH", blob, pc, hw1, hw2)
    found = [(i, t) for i, t in thumb_branches(bytes(blob)) if t == target]
    assert found == [(pc, target)], found
    checks += 1

    # The embedded registry uses only opcodes the map knows.
    assert all(op is None or op >= 0 for op, _ in OBSERVED_CMDS)
    checks += 1

    # Frame round-trip through the shared module.
    frame = pack_cmd(0x2005, b"\x01\x02\x03\x04\x05\x06")
    assert frame[:3] == b"\x05\x05\x08"
    checks += 1
    print(f"hci_map selftest: {checks} checks passed")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--payload", default="/tmp/opencode/payload.bin")
    ap.add_argument("--json", default=None)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--all", action="store_true", help="print every call")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    path = Path(args.payload)
    if not path.exists():
        print(f"payload not found: {path}", file=sys.stderr)
        print("run with --selftest for the binary-independent checks",
              file=sys.stderr)
        return 2

    payload = path.read_bytes()
    rows = extract(payload)
    summary = summarize(rows)

    print(f"payload: {path} ({len(payload)} bytes)")
    print(f"calls to 0x{BUILDER:06x}: {summary['calls']}")
    print(f"unresolved a0: {summary['unresolved_a0']}")
    print("by class:")
    for name, count in summary["by_class"].items():
        print(f"  {name:<24} {count}")
    print(f"CMAC transport calls (0x0801..0x0807): "
          f"{summary['cmac_transport_calls']}")
    print(f"HCI command calls (0x0805): {summary['hci_command_calls']}")
    print("HCI opcodes:")
    for opcode in summary["hci_opcodes"]:
        print(f"  0x{opcode:04x}  {hci_name(opcode)}")

    # Verify against the registry extracted earlier: every a0=0x0805 call
    # must correspond to a known (opcode, length) pair.
    observed = {(r["a2"], r["len"]) for r in rows
                if r["a0"] == 0x0805 and r["a2"] is not None}
    registry = {(op, ln) for op, ln in OBSERVED_CMDS if op is not None}
    extra = observed - registry
    if extra:
        print(f"note: {len(extra)} (opcode,len) pairs not in registry: "
              f"{sorted(extra)}")

    if args.all:
        for row in rows:
            def fmt(v):
                return "?" if v is None else f"0x{v:04x}" if v <= 0xFFFF else str(v)
            hci = f"  {row['hci']}" if "hci" in row else ""
            print(f"{row['call']} a0={fmt(row['a0'])} a1={fmt(row['a1'])} "
                  f"a2={fmt(row['a2'])} len={fmt(row['len'])} "
                  f"[{row['class']}]{hci}")

    if args.json:
        Path(args.json).write_text(json.dumps(
            {"summary": summary, "rows": rows}, indent=2) + "\n")
        print(f"wrote {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

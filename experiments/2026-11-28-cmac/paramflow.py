#!/usr/bin/env python3
"""
paramflow.py - trace consumers of the CMAC image parameter block.

The earlier ad-hoc scan (reviewed 2026-11-30) was unreliable: it kept a
"this register holds the parameter base" map after the register had been
overwritten, so most of its hits were false.  This pass fixes that with
three rules:

  1. The destination register is derived from the operands (capstone's
     regs_write is wrong for Thumb: a `push {..., lr}` reports only `sp`).
     Every write invalidates that register unless the instruction explicitly
     propagates a known symbol.
  2. Only explicit movement is propagated: mov/movs, add/sub with one
     constant operand, lsl/lsr with an immediate, ldr/ldrh/ldrb from a
     tracked base, pc-relative literal loads and adr.
  3. Small loops are unrolled by a bounded emulator that evaluates `cmp`
     against tracked constants, so `for (i = 0; i < 16; i++)` is traced with
     all 16 values instead of one.

Symbols: ('p', off) = parameter block + off, ('c', v) = constant,
('a', addr) = address, ('v',) = value read from memory, None = unknown.

Usage:
    python3 paramflow.py              # consumers of the six calibration fields
    python3 paramflow.py --reads      # every direct parameter read
    python3 paramflow.py --calls      # call sites with a constant r0
    python3 paramflow.py --func 0x3658
    python3 paramflow.py --selftest
    python3 paramflow.py --json
    python3 paramflow.py --image PATH

The image is built by `cmac_descriptor.py` from the stock firmware.
"""
import json
import struct
import sys

import capstone

PARAM_OFF = 0x151BC
IMAGE = "cmac_v1.0.0.bin"
FALLBACKS = ("cmac_v1.0.0.bin", "/tmp/opencode/cmac_v1.0.0.bin")

FIELDS = {
    0x0A: "cal 0x07",
    0x12: "cal 0x40",
    0x14: "cal 0x41",
    0x15: "cal 0x42",
    0x16: "cal 0x43",
    0x18: "cal 0x44",
}

CALLER_SAVED = (capstone.arm.ARM_REG_R0, capstone.arm.ARM_REG_R1,
                capstone.arm.ARM_REG_R2, capstone.arm.ARM_REG_R3,
                capstone.arm.ARM_REG_R12, capstone.arm.ARM_REG_LR)

NO_DEST = ("str", "strh", "strb", "strd", "cmp", "tst", "teq", "cmn",
           "push", "b", "bx", "bl", "blx", "nop", "bkpt", "it", "cbz",
           "cbnz", "adc", "sbc")

def cond_true(cond, a, b):
    """Evaluate a Thumb condition on two known constants.

    Only the cases that stay exact on 32-bit values are implemented; anything
    else returns None and the emulator falls through instead of guessing.
    """
    ua, ub = a & 0xFFFFFFFF, b & 0xFFFFFFFF
    if cond == "eq":
        return ua == ub
    if cond == "ne":
        return ua != ub
    if cond in ("cs", "hs"):
        return ua >= ub
    if cond in ("cc", "lo"):
        return ua < ub
    if cond == "hi":
        return ua > ub
    if cond == "ls":
        return ua <= ub
    if cond == "mi":
        return (ua >> 31) == 1
    if cond == "pl":
        return (ua >> 31) == 0
    return None


COND = ("eq", "ne", "cs", "hs", "cc", "lo", "hi", "ls", "mi", "pl")


def open_image(argv):
    for i, a in enumerate(argv):
        if a == "--image" and i + 1 < len(argv):
            return open(argv[i + 1], "rb").read()
        if a.startswith("--image="):
            return open(a.split("=", 1)[1], "rb").read()
    for path in FALLBACKS:
        try:
            return open(path, "rb").read()
        except OSError:
            continue
    raise SystemExit("paramflow: no CMAC image; pass --image PATH "
                     "(build it with cmac_descriptor.py)")


def decoder():
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.detail = True
    return md


def dest_regs(ins):
    kind = ins.mnemonic.split(".")[0]
    if kind == "pop":
        return [op.reg for op in ins.operands
                if op.type == capstone.arm.ARM_OP_REG]
    if kind in NO_DEST:
        return []
    if ins.operands and ins.operands[0].type == capstone.arm.ARM_OP_REG:
        return [ins.operands[0].reg]
    return []


def reg_of(op):
    return op.reg if op.type == capstone.arm.ARM_OP_REG else None


def sym_add(sym, k):
    if sym is None:
        return None
    tag, v = sym
    if tag in ("p", "c", "a"):
        return (tag, v + k)
    return None


def step(ins, regs, blob):
    """Apply one instruction.  Returns (reads, calls, new_regs, cmp)."""
    ops = ins.operands
    kind = ins.mnemonic.split(".")[0]
    new = {}
    reads = []
    calls = []
    cmp = None

    if kind == "ldr" and len(ops) == 2 and \
            ops[1].type == capstone.arm.ARM_OP_MEM and \
            ops[1].mem.base == capstone.arm.ARM_REG_PC:
        lit = (ins.address + 4 & ~3) + ops[1].mem.disp
        rd = reg_of(ops[0])
        if rd is not None and 0 <= lit and lit + 4 <= len(blob):
            v = struct.unpack_from("<I", blob, lit)[0]
            new[rd] = ("p", 0) if v == PARAM_OFF else ("c", v)
    elif kind in ("mov", "movs", "uxth", "uxtb", "sxth", "sxtb") and len(ops) == 2:
        rd = reg_of(ops[0])
        if rd is not None and ops[1].type == capstone.arm.ARM_OP_REG:
            new[rd] = regs.get(reg_of(ops[1]))
        elif rd is not None and ops[1].type == capstone.arm.ARM_OP_IMM:
            new[rd] = ("c", ops[1].imm)
    elif kind in ("add", "adds", "sub", "subs"):
        rd = reg_of(ops[0]) if ops else None
        if rd is not None and len(ops) == 3:
            if ops[2].type == capstone.arm.ARM_OP_IMM:
                k = ops[2].imm if kind.startswith("add") else -ops[2].imm
                new[rd] = sym_add(regs.get(reg_of(ops[1])), k)
            else:
                a, b = regs.get(reg_of(ops[1])), regs.get(reg_of(ops[2]))
                if kind.startswith("add") and a and b and b[0] == "c" \
                        and a[0] in ("p", "a", "c"):
                    new[rd] = sym_add(a, b[1])
                elif kind.startswith("add") and a and b and a[0] == "c" \
                        and b[0] in ("p", "a", "c"):
                    new[rd] = sym_add(b, a[1])
                elif not kind.startswith("add") and a and b and b[0] == "c":
                    new[rd] = sym_add(a, -b[1])
                else:
                    new[rd] = None
        elif rd is not None and len(ops) == 2 and \
                ops[1].type == capstone.arm.ARM_OP_IMM:
            k = ops[1].imm if kind.startswith("add") else -ops[1].imm
            new[rd] = sym_add(regs.get(rd), k)
    elif kind in ("lsl", "lsls", "lsr", "lsrs") and len(ops) == 3 and \
            ops[2].type == capstone.arm.ARM_OP_IMM:
        rd, s = reg_of(ops[0]), regs.get(reg_of(ops[1]))
        if rd is not None and s is not None and s[0] == "c":
            sh = ops[2].imm
            new[rd] = ("c", ((s[1] << sh) if kind.startswith("lsl")
                             else (s[1] >> sh)) & 0xFFFFFFFF)
    elif kind in ("ldr", "ldrh", "ldrb", "ldrsb", "ldrsh") and \
            len(ops) == 2 and ops[1].type == capstone.arm.ARM_OP_MEM:
        rd = reg_of(ops[0])
        base_sym = regs.get(ops[1].mem.base)
        if rd is not None and base_sym is not None and base_sym[0] == "p":
            width = {"ldrb": 1, "ldrh": 2}.get(kind, 4)
            reads.append((ins.address, width, base_sym[1] + ops[1].mem.disp,
                          ins.reg_name(rd)))
            new[rd] = ("v",)
        elif rd is not None:
            new[rd] = None
    elif kind in ("cmp", "cmn", "tst") and len(ops) == 2:
        a = regs.get(reg_of(ops[0]))
        if ops[1].type == capstone.arm.ARM_OP_IMM:
            b = ("c", ops[1].imm)
        else:
            b = regs.get(reg_of(ops[1]))
        if a is not None and b is not None and a[0] == "c" and b[0] == "c":
            cmp = (a[1], b[1])
    elif kind == "adr" and len(ops) == 2 and \
            ops[1].type == capstone.arm.ARM_OP_IMM:
        rd = reg_of(ops[0])
        if rd is not None:
            new[rd] = ("a", ops[1].imm)
    elif kind in ("bl", "blx"):
        tgt = None
        if ops and ops[0].type == capstone.arm.ARM_OP_IMM:
            tgt = ops[0].imm
        elif ops and ops[0].type == capstone.arm.ARM_OP_REG:
            tgt = ops[0].reg
        calls.append((ins.address, tgt,
                          regs.get(capstone.arm.ARM_REG_R0)))

    out = dict(regs)
    for r in dest_regs(ins):
        if r in new:
            out[r] = new[r]
        else:
            out.pop(r, None)
    if kind in ("bl", "blx"):
        for r in CALLER_SAVED:
            out.pop(r, None)
    return reads, calls, out, cmp


def decode_all(blob):
    md = decoder()
    insns = []
    bad = []
    pos = 0
    while pos < len(blob):
        got = False
        for i in md.disasm(blob[pos:], pos):
            insns.append(i)
            got = True
            pos = i.address + i.size
        if not got or pos < len(blob):
            bad.append(pos)
            pos += 2 if pos % 2 == 0 else 1
    return insns, bad


def functions(insns):
    """Split into code blocks.

    A push that saves lr starts one; a pop that restores pc or a bx ends it.
    Prologue-less blocks between a return and the next prologue are kept as
    well: the 0x107/0x108 vendor calls live in such a block and would
    otherwise be invisible.
    """
    out = []
    cur = None
    for i in insns:
        if i.mnemonic.startswith("push") and "lr" in i.op_str:
            if cur:
                out.append(cur)
            cur = [i]
            continue
        if cur is None:
            cur = [i]
            continue
        cur.append(i)
        if (i.mnemonic.startswith("pop") and "pc" in i.op_str) or \
                i.mnemonic.startswith("bx"):
            out.append(cur)
            cur = None
    if cur and len(cur) > 3:
        out.append(cur)
    return out


def emulate(func, blob, budget=40000):
    """Walk a function, following branches with constant conditions."""
    by_addr = {i.address: i for i in func}
    base = func[0].address
    last = func[-1].address + func[-1].size
    regs = {}
    reads = []
    calls = []
    pc = base
    steps = 0
    last_cmp = None
    while base <= pc < last and steps < budget:
        ins = by_addr.get(pc)
        if ins is None:
            break
        r, c, regs, cmp = step(ins, regs, blob)
        reads += r
        calls += c
        if cmp is not None:
            last_cmp = cmp
        steps += 1
        nxt = pc + ins.size
        kind = ins.mnemonic.split(".")[0]
        if kind in ("bl", "blx"):
            pc = nxt
            continue
        if kind == "bx":
            break
        if kind in ("pop",) and "pc" in ins.op_str:
            break
        target = None
        if ins.operands and ins.operands[-1].type == capstone.arm.ARM_OP_IMM:
            target = ins.operands[-1].imm
        if kind == "b" and target is not None:
            pc = target
            continue
        cond = kind[1:] if kind.startswith("b") and len(kind) > 1 else None
        if cond in COND and target is not None:
            if last_cmp is None:
                pc = nxt            # condition unknown: fall through
                continue
            a, b = last_cmp
            take = cond_true(cond, a, b)
            if take is True:
                pc = target
            elif take is False:
                pc = nxt
            else:
                pc = nxt
            continue
        if kind in ("cbz", "cbnz"):
            v = regs.get(reg_of(ins.operands[0]))
            if target is not None and v is not None and v[0] == "c":
                zero = v[1] == 0
                pc = target if (zero == (kind == "cbz")) else nxt
                continue
        pc = nxt
    return reads, calls


def run(blob):
    insns, _ = decode_all(blob)
    out = []
    for f in functions(insns):
        reads, calls = emulate(f, blob)
        if reads or calls:
            out.append({"start": f[0].address, "end": f[-1].address,
                        "reads": reads, "calls": calls})
    return out


def find_func(recs, addr):
    for r in recs:
        if r["start"] <= addr <= r["end"]:
            return r
    return None


def selftest(argv):
    blob = open_image(argv)
    recs = run(blob)
    ch = [r for r in recs if r["start"] == 0xE0C0]
    checks = []
    checks.append(("0xe0c0 located", len(ch) == 1))
    if ch:
        offs = sorted({x[2] for x in ch[0]["reads"]})
        want = [0x26 + 4 * i for i in range(16)]
        checks.append(("0xe0c0 reads all 16 channel values",
                       all(w in offs for w in want)))
    total = sum(len(r["reads"]) for r in recs)
    checks.append(("direct reads are a small set", 10 <= total <= 80))
    checks.append(("no absurd offsets",
                   not any(o < 0 or o > 0x80
                           for r in recs for (a, w, o, d) in r["reads"])))
    # The 0x107 / 0x108 vendor calls sit in the same function as the
    # cal 0x40/0x41 pair at 0x3658.
    f = find_func(recs, 0x3658)
    got = sorted({r0[1] for (a, t, r0) in f["calls"]
                  if r0 and r0[0] == "c" and t == 0x586C}) if f else []
    checks.append(("0x107/0x108 calls traced", 0x107 in got and 0x108 in got))
    ok = True
    for name, cond in checks:
        print(f"  {'PASS' if cond else 'FAIL'}: {name}")
        ok = ok and cond
    print(f"paramflow selftest: {len(checks)} checks "
          f"{'passed' if ok else 'FAILED'}")
    return 0 if ok else 1


def main(argv):
    if "--selftest" in argv:
        return selftest(argv)
    blob = open_image(argv)
    recs = run(blob)

    if "--json" in argv:
        print(json.dumps(recs, indent=1))
        return 0

    if "--func" in argv:
        addr = int(argv[argv.index("--func") + 1], 0)
        f = find_func(recs, addr)
        if f is None:
            print("no record for that address")
            return 1
        print(f"function 0x{f['start']:05x}..0x{f['end']:05x}")
        for a, w, o, d in f["reads"]:
            print(f"  0x{a:05x}  {w}B  param+0x{o:02x} -> {d}")
        for a, t, r0 in f["calls"]:
            if r0 and r0[0] == "c":
                tt = f"0x{t:05x}" if isinstance(t, int) else str(t)
                print(f"  call 0x{a:05x} -> {tt}  r0=0x{r0[1]:x}")
        return 0

    if "--calls" in argv:
        for r in recs:
            for a, t, r0 in r["calls"]:
                if r0 and r0[0] == "c":
                    tt = f"0x{t:05x}" if isinstance(t, int) else str(t)
                    print(f"0x{a:05x} f=0x{r['start']:05x} -> {tt} "
                          f"r0=0x{r0[1]:x}")
        return 0

    if "--reads" in argv:
        for r in recs:
            for a, w, o, d in r["reads"]:
                label = FIELDS.get(o, "")
                print(f"0x{a:05x} f=0x{r['start']:05x} {w}B +0x{o:02x} "
                      f"-> {d} {label}")
        return 0

    lines = []
    for r in recs:
        hits = [x for x in r["reads"] if x[2] in FIELDS]
        if not hits:
            continue
        lines.append(f"function 0x{r['start']:05x}..0x{r['end']:05x}")
        for a, w, o, d in hits:
            lines.append(f"  0x{a:05x}  {w}B  param+0x{o:02x} "
                         f"({FIELDS[o]}) -> {d}")
        for a, t, r0 in r["calls"]:
            if r0 and r0[0] == "c":
                tt = f"0x{t:05x}" if isinstance(t, int) else str(t)
                lines.append(f"    call 0x{a:05x} -> {tt}  r0=0x{r0[1]:x}")
    print("\n".join(lines) if lines else "no direct consumers of the six fields")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

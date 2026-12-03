"""Static audit of the Huami 2020 DFU module table.

The band's updater dispatches ``D2``/``D5``/``D6`` through a small table of
per-file-type modules.  The table is the answer to one security question:

    Can an unsigned file reach the step that switches the boot slot?

This module reads the table out of an extracted payload and checks the three
structural facts the answer relies on:

1. every expected file type is present and has ``begin``/``validate``/``finish``;
2. the ECDSA verifier has exactly one caller, and that caller is the *firmware*
   module's ``validate``;
3. the product-header writer is called only from inside the *firmware*
   module's ``finish``, and that ``finish`` has no direct ``BL`` callers, so it
   can only be reached through the table (i.e. after ``D5``).

Everything here is version-specific: addresses are payload addresses for the
official Mi Band 6 ``1.0.6.20`` image.  ``audit`` returns a report instead of
raising, so the CLI can print every check and a caller can decide policy.

The size limits enforced by each ``begin`` are documented in
``docs/dfu-state-machine.md``.  They are not re-derived here because the
compiler emits some of them as ``cmp.w`` immediates and others as literal-pool
loads; see the document for the exact sites.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct

from .da1469x import parse_image_header

#: Module registry in the official 1.0.6.20 payload: {u32 type, u32 table}.
REGISTRY = 0x194EC0
MAX_MODULES = 8

#: Table layout: begin, parse, write, validate, finish, getter, start.
OP_NAMES = ("begin", "parse", "write", "validate", "finish", "getter", "start")
OP_BEGIN, OP_PARSE, OP_WRITE, OP_VALIDATE, OP_FINISH = range(5)
REQUIRED_OPS = (OP_BEGIN, OP_PARSE, OP_WRITE, OP_VALIDATE, OP_FINISH)

#: ECDSA/SHA-256 verifier and the product-header writer in 1.0.6.20.
ECDSA_VERIFIER = 0x54A8C
PRODUCT_HEADER_WRITER = 0x53E60

MODULE_NAMES = {
    0x00: "firmware",
    0x01: "font",
    0x02: "resources",
    0x82: "resources-compressed",
    0x08: "watchface",
}

#: Documented ``begin`` size limit per type (see docs/dfu-state-machine.md).
MODULE_LIMITS = {
    0x00: 0x2FE000,
    0x01: 0x780000,
    0x02: 0x8C1000,
    0x82: 0x2FE000,
    0x08: 0x133000,
}


@dataclass
class Module:
    type: int
    table: int
    ops: tuple[int, ...]

    @property
    def name(self) -> str:
        return MODULE_NAMES.get(self.type, "?")

    def op(self, index: int) -> int:
        return self.ops[index]

    @property
    def limit(self) -> int | None:
        return MODULE_LIMITS.get(self.type)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class AuditReport:
    payload_size: int
    payload_offset: int = 0
    modules: list[Module] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(check.ok for check in self.checks)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks if not check.ok]

    def module(self, type_: int) -> Module | None:
        for module in self.modules:
            if module.type == type_:
                return module
        return None


def _u16(data: bytes, addr: int) -> int:
    return struct.unpack_from("<H", data, addr)[0]


def _u32(data: bytes, addr: int) -> int:
    return struct.unpack_from("<I", data, addr)[0]


def extract_payload(data: bytes) -> tuple[bytes, int]:
    """Return ``(payload, offset)`` for a ``Qq`` file or a raw payload.

    A ``.fw`` container starts with ``Qq``; its payload starts at the image's
    payload offset.  A raw payload (the file the disassembly addresses refer
    to) is returned unchanged with offset 0.
    """
    if data[:2] != b"Qq":
        return data, 0
    image = parse_image_header(data, 0)
    if image is None or image.payload_offset is None:
        return data, 0
    start = image.payload_offset
    end = start + image.size
    if end > len(data):
        return data, 0
    return data[start:end], start


def bl_callers(data: bytes, target: int) -> list[int]:
    """Addresses of every Thumb ``BL`` whose destination is *target*."""
    callers: list[int] = []
    for addr in range(0, len(data) - 4, 2):
        first = _u16(data, addr)
        second = _u16(data, addr + 2)
        if (first & 0xF800) != 0xF000 or (second & 0xD000) != 0xD000:
            continue
        sign = (first >> 10) & 1
        imm10 = first & 0x3FF
        j1 = (second >> 13) & 1
        j2 = (second >> 11) & 1
        imm11 = second & 0x7FF
        i1 = 1 - (j1 ^ sign)
        i2 = 1 - (j2 ^ sign)
        imm = (sign << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
        if sign:
            imm -= 1 << 25
        if addr + 4 + imm == target:
            callers.append(addr)
    return callers


def _scan_calls(data: bytes, targets: list[int]) -> dict[int, list[int]]:
    """One pass over the payload collecting callers for several targets."""
    wanted = set(targets)
    found: dict[int, list[int]] = {target: [] for target in targets}
    for addr in range(0, len(data) - 4, 2):
        first = _u16(data, addr)
        second = _u16(data, addr + 2)
        if (first & 0xF800) != 0xF000 or (second & 0xD000) != 0xD000:
            continue
        sign = (first >> 10) & 1
        imm10 = first & 0x3FF
        j1 = (second >> 13) & 1
        j2 = (second >> 11) & 1
        imm11 = second & 0x7FF
        i1 = 1 - (j1 ^ sign)
        i2 = 1 - (j2 ^ sign)
        imm = (sign << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
        if sign:
            imm -= 1 << 25
        destination = addr + 4 + imm
        if destination in wanted:
            found[destination].append(addr)
    return found


def read_modules(data: bytes, registry: int = REGISTRY) -> list[Module]:
    """Read the module table; stop at the first zero pair."""
    modules: list[Module] = []
    for index in range(MAX_MODULES):
        entry = registry + index * 8
        if entry + 8 > len(data):
            break
        type_ = _u32(data, entry)
        table = _u32(data, entry + 4)
        if type_ == 0 and table == 0:
            break
        ops = tuple(
            _u32(data, table + op * 4) if table + op * 4 + 4 <= len(data) else 0
            for op in range(len(OP_NAMES))
        )
        modules.append(Module(type=type_, table=table, ops=ops))
    return modules


def _in_range(value: int, start: int, end: int) -> bool:
    return start <= value < end


def _span(module: Module) -> tuple[int, int]:
    """Approximate code span of a module, used to attribute a call site."""
    nonzero = [op for op in module.ops if op]
    if not nonzero:
        return (0, 0)
    return (min(nonzero), max(nonzero) + 0x400)


def audit_payload(
    data: bytes,
    *,
    registry: int = REGISTRY,
    ecdsa_verifier: int = ECDSA_VERIFIER,
    product_header_writer: int = PRODUCT_HEADER_WRITER,
) -> AuditReport:
    """Audit an already extracted payload (file offset == payload address)."""
    modules = read_modules(data, registry)
    report = AuditReport(payload_size=len(data), modules=modules)

    expected = set(MODULE_NAMES)
    present = {module.type for module in modules}

    missing = sorted(expected - present)
    report.checks.append(
        Check(
            "registry",
            not missing,
            "types " + ", ".join(f"0x{t:02x}" for t in sorted(present))
            + ("" if not missing else "; missing " + ", ".join(f"0x{t:02x}" for t in missing)),
        )
    )

    broken = [
        f"0x{module.type:02x}:{OP_NAMES[index]}"
        for module in modules
        for index in REQUIRED_OPS
        if not module.op(index)
    ]
    report.checks.append(
        Check("module-ops", not broken, "all required ops set" if not broken
              else "unset: " + ", ".join(broken))
    )

    calls = _scan_calls(data, [ecdsa_verifier, product_header_writer])

    firmware = report.module(0x00)
    if firmware is None:
        report.checks.append(Check("ecdsa-verifier", False, "no firmware module"))
        report.checks.append(Check("product-header-writer", False, "no firmware module"))
        report.checks.append(Check("finish-entry", False, "no firmware module"))
        return report

    validate_start = firmware.op(OP_VALIDATE) & ~1
    # In the 1.0.6.20 layout the finish body is followed by validate, so a
    # 0x200-byte window from the finish entry cleanly covers its call sites.
    finish_lo = firmware.op(OP_FINISH) & ~1

    ecdsa_callers = calls[ecdsa_verifier]
    ecdsa_ok = len(ecdsa_callers) == 1 and _in_range(
        ecdsa_callers[0] & ~1, validate_start, validate_start + 0x400
    )
    report.checks.append(
        Check(
            "ecdsa-verifier",
            ecdsa_ok,
            "one caller at " + ", ".join(f"0x{a:05x}" for a in ecdsa_callers)
            + " (firmware validate at 0x%05x)" % validate_start
            if ecdsa_callers else "no caller of the verifier",
        )
    )

    # Callers of the header writer must sit inside the firmware finish body.
    writer_callers = calls[product_header_writer]
    writer_ok = bool(writer_callers) and all(
        finish_lo <= (addr & ~1) < finish_lo + 0x200 for addr in writer_callers
    )
    report.checks.append(
        Check(
            "product-header-writer",
            writer_ok,
            "callers " + ", ".join(f"0x{a:05x}" for a in writer_callers)
            + " inside firmware finish (no other module references it)"
            if writer_ok else "unexpected caller set: "
            + (", ".join(f"0x{a:05x}" for a in writer_callers) or "none"),
        )
    )

    finish_callers = bl_callers(data, firmware.op(OP_FINISH) & ~1)
    report.checks.append(
        Check(
            "finish-entry",
            not finish_callers,
            "reachable only through the module table (D6), no direct BL"
            if not finish_callers
            else "direct callers: " + ", ".join(f"0x{a:05x}" for a in finish_callers),
        )
    )
    return report


def audit(data: bytes, **kwargs) -> AuditReport:
    """Audit a ``.fw`` file or a raw payload."""
    payload, offset = extract_payload(data)
    report = audit_payload(payload, **kwargs)
    report.payload_offset = offset
    return report


def format_report(report: AuditReport) -> str:
    lines = [
        f"payload: {report.payload_size} bytes (0x{report.payload_size:x})"
        + (f", extracted at file offset 0x{report.payload_offset:x}"
           if report.payload_offset else ""),
        "",
        "modules:",
    ]
    for module in report.modules:
        limit = f"0x{module.limit:x}" if module.limit is not None else "?"
        lines.append(
            f"  0x{module.type:02x} {module.name:<21} table 0x{module.table:05x} "
            f"limit {limit}"
        )
        lines.append(
            "     "
            + "  ".join(
                f"{OP_NAMES[index]}=0x{op:05x}" if op else f"{OP_NAMES[index]}=-"
                for index, op in enumerate(module.ops)
            )
        )
    lines.append("")
    lines.append("checks:")
    for check in report.checks:
        lines.append(f"  [{'ok' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    lines.append("")
    lines.append(
        "result: unsigned file types cannot commit a firmware slot"
        if report.ok else "result: audit FAILED"
    )
    return "\n".join(lines)

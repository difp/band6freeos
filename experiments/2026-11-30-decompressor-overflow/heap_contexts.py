#!/usr/bin/env python3
"""Trace the D6 decompressor buffer on the real allocator.

The heap model in `AUDIT.md` §B used to keep the two 0x2000-byte D2 data
buffers live at D6.  The stock D5 handler (`0x53678`) actually frees both
before it queues validation, which changes the first-fit result.  This script
loads the post-boot SRAM snapshot and runs the firmware's own `malloc`
(`0xdf14c`) / `free` (`0xdf258`) for the accurate D2 -> D5 -> D6 sequence.

It reports the 0x1400-byte decompressor buffer for:

  * the old model (buffers still allocated);
  * the actual sequence (D5 frees them);
  * the actual sequence plus the two real 0x14 contexts;
  * the actual sequence plus a small and a large extra allocation, showing
    the tolerance boundary.

Usage (from this directory):

    PYTHONPATH=/tmp/opencode/pylibs python3 heap_contexts.py \
        /tmp/opencode/payload_patched.bin /tmp/opencode/boot_sram.bin

The snapshot is produced by:

    PYTHONPATH=/tmp/opencode/pylibs python3 boot_heap.py \
        /tmp/opencode/payload_patched.bin /tmp/opencode/boot_sram.bin
"""

from __future__ import annotations

import struct
import sys

from unicorn.arm_const import UC_ARM_REG_SP

from poc_alloc import CTRL, Alloc

SRAM_BASE = 0x2000_0000
OLD_BUF = 0x2001_8F80
D6_BUF = 0x2001_4F70


def u32(uc, address: int) -> int:
    return struct.unpack("<I", uc.mem_read(address, 4))[0]


def run(payload: bytes, snapshot: bytes, label: str, *,
        free_d5: bool, contexts: bool, extra: int = 0) -> int:
    a = Alloc(payload)
    uc = a.uc
    uc.mem_write(SRAM_BASE, snapshot)
    uc.reg_write(UC_ARM_REG_SP, 0x2007_FF00)

    # A live allocation made before D2 (e.g. a BLE connection context).
    extra_ptr = a.malloc(extra) if extra else None
    session = a.malloc(0x48)
    buffers = [a.malloc(0x2000), a.malloc(0x2000)]
    timer = a.malloc(0x2C)
    d5ctx = None
    if free_d5:
        # D5 (0x53680/0x53696) frees both data buffers before validation.
        a.free(buffers[0])
        a.free(buffers[1])
        if contexts:
            d5ctx = a.malloc(0x14)
    crc = a.malloc(0x1000)
    if not free_d5 and contexts:
        d5ctx = a.malloc(0x14)
    a.free(crc)
    d6ctx = a.malloc(0x14) if contexts else None
    buf = a.malloc(0x1400)
    out = a.malloc(0x1000)
    state = a.malloc(4)

    print(f"== {label}")
    print(f"   session=0x{session:08x} buffers={[hex(x) for x in buffers]} "
          f"timer=0x{timer:08x} extra={extra_ptr and hex(extra_ptr)}")
    print(f"   d5ctx={d5ctx and hex(d5ctx)} crc=0x{crc:08x} "
          f"d6ctx={d6ctx and hex(d6ctx)}")
    print(f"   buf=0x{buf:08x} out=0x{out:08x} state=0x{state:08x}")
    return buf


def main(argv: list[str]) -> int:
    payload_path = argv[1] if len(argv) > 1 else "payload_patched.bin"
    snapshot_path = argv[2] if len(argv) > 2 else "boot_sram.bin"
    payload = open(payload_path, "rb").read()
    snapshot = open(snapshot_path, "rb").read()
    if len(snapshot) != 0x80000:
        raise SystemExit(f"snapshot is {len(snapshot)} bytes, want 0x80000")

    old = run(payload, snapshot, "old model: data buffers still live",
              free_d5=False, contexts=False)
    actual = run(payload, snapshot, "actual D5: buffers freed",
                 free_d5=True, contexts=False)
    with_ctx = run(payload, snapshot, "actual D5 + D5/D6 0x14 contexts",
                   free_d5=True, contexts=True)
    small = run(payload, snapshot, "actual + extra 0x400 (small chunk)",
                free_d5=True, contexts=True, extra=0x400)
    large = run(payload, snapshot, "actual + extra 0xc00 (spills to big chunk)",
                free_d5=True, contexts=True, extra=0xC00)

    print()
    print(f"old model buf:      0x{old:08x}")
    print(f"actual D6 buf:      0x{actual:08x} "
          f"(delta from old {actual - old:+#x})")
    print(f"contexts unchanged: {with_ctx == actual}")
    print(f"small extra unchanged: {small == actual}")
    print(f"large extra shift:  {large - actual:+#x}")
    ok = old == OLD_BUF and actual == D6_BUF and with_ctx == actual \
        and small == actual and large != actual
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

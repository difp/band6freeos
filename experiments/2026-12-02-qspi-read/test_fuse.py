#!/usr/bin/env python3
"""Offline checks for the RAM-rehearsal launch fuse in live_ramboot.py.

The fuse is what keeps a series of failed boots from putting the band on
its update screen.  It must count only real launches, refuse the second
one inside the window, prune stale entries, and survive a corrupt state
file.  No BLE is touched here.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import live_ramboot as lr  # noqa: E402

checks = 0
failures = 0


def check(cond: bool, what: str) -> None:
    global checks, failures
    checks += 1
    if cond:
        print(f"  PASS: {what}")
    else:
        failures += 1
        print(f"  FAIL: {what}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        fuse = pathlib.Path(tmp) / "fuse.json"
        os.environ[lr.FUSE_ENV] = str(fuse)

        # Missing state: allowed, reported as zero.
        check(lr.fuse_check(False), "missing fuse file allows a launch")
        check(lr.fuse_recent(lr.fuse_load()) == [],
              "missing fuse file loads as empty")

        # One launch inside the window: refused, force overrides.
        fuse.write_text(json.dumps({"launches": [time.time()]}))
        check(not lr.fuse_check(False), "second launch in window refused")
        check(lr.fuse_check(True), "--force-fuse overrides the fuse")
        check(len(lr.fuse_recent(lr.fuse_load())) == 1,
              "refusal does not consume a launch")

        # A launch older than the window is stale and ignored.
        fuse.write_text(json.dumps(
            {"launches": [time.time() - lr.FUSE_WINDOW_S - 5.0]}))
        check(lr.fuse_check(False), "stale launch no longer blocks")
        check(lr.fuse_recent(lr.fuse_load()) == [],
              "stale launch pruned on read")

        # Recording appends, prunes the stale entry, and stores the image.
        lr.fuse_record(b"test-image")
        state = json.loads(fuse.read_text())
        check(len(state["launches"]) == 1, "record keeps one fresh launch")
        check(state["last_image"] ==
              hashlib.sha256(b"test-image").hexdigest(),
              "record stores the image sha256")
        check("last_at" in state, "record stores a timestamp")
        check(not lr.fuse_check(False), "recorded launch blocks the next one")

        # load must not explode on garbage or a wrong schema.
        fuse.write_text("{not json")
        check(lr.fuse_load() == {"launches": []}, "corrupt json is ignored")
        fuse.write_text(json.dumps({"launches": "nope"}))
        check(lr.fuse_load() == {"launches": []}, "bad schema is ignored")
        fuse.write_text(json.dumps({"launches": [1, "x", None, 2.5]}))
        check(len(lr.fuse_recent(lr.fuse_load(), now=3.0)) == 2,
              "non-numeric entries are skipped")

        # The env override is what the test is using.
        check(lr.fuse_path() == fuse, "MIBAND6_RAMBOOT_FUSE overrides path")

        os.environ.pop(lr.FUSE_ENV, None)

    print(f"\n{checks - failures}/{checks} fuse checks passed")
    return 1 if failures else 0


raise SystemExit(main())

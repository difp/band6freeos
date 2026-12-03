"""Smoke tests for the command-line entry point."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from miband6lab.cli import main  # noqa: E402


class CliTests(unittest.TestCase):
    def _run(self, args: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(args)
        return code, out.getvalue()

    def test_huami_text_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watchface.bin"
            data = bytearray(0x100)
            data[0:4] = b"UIHH"
            data[4] = 1
            path.write_bytes(bytes(data))
            code, output = self._run(["huami", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("type:      watchface", output)

    def test_flash_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dump.bin"
            path.write_bytes(b"\xFF" * 0x10000)
            code, output = self._run(["flash", str(path), "--json"])
        self.assertEqual(code, 0)
        parsed = json.loads(output)
        self.assertEqual(parsed["size"], 0x10000)

    def test_otp_text_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "otp.bin"
            path.write_bytes(bytes(0x1000))
            code, output = self._run(["otp", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("OTP: 4096 bytes", output)

    def test_dfu_flash_blocks_unsigned_bypass_before_ble(self) -> None:
        from miband6lab import image

        payload = (0x20001000).to_bytes(4, "little") + (0x101).to_bytes(4, "little")
        payload += bytes(0x1000 - len(payload))
        built = image.build_image(payload, version="0.1.0.0")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.fw"
            path.write_bytes(built.data)
            err = io.StringIO()
            out = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                code = main([
                    "dfu", "flash", str(path), "--skip-validate", "--yes",
                    "--address", "AA:BB:CC:DD:EE:FF",
                    "--key-hex", "00" * 16,
                ])
        self.assertEqual(code, 3)
        self.assertIn("--accept-brick-risk", err.getvalue())
        self.assertIn("md5:", out.getvalue())
        self.assertIn("safety:    BLOCKED", out.getvalue())

    def test_dfu_flash_rejects_short_key_before_ble(self) -> None:
        from miband6lab import image

        payload = (0x20001000).to_bytes(4, "little") + (0x101).to_bytes(4, "little")
        payload += bytes(0x1000 - len(payload))
        built = image.build_image(payload, version="0.1.0.0")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.fw"
            path.write_bytes(built.data)
            err = io.StringIO()
            out = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                code = main([
                    "dfu", "flash", str(path), "--skip-validate", "--yes",
                    "--accept-brick-risk",
                    "--address", "AA:BB:CC:DD:EE:FF",
                    "--key-hex", "00" * 15,
                ])
        self.assertEqual(code, 2)
        self.assertIn("16 bytes", err.getvalue())

    def test_dfu_flash_accepts_non_firmware_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.bin"
            path.write_bytes(bytes(0x2420))
            code, output = self._run([
                "dfu", "flash", str(path), "--type", "resources-compressed",
            ])
        self.assertEqual(code, 0)
        self.assertIn("resources-compressed", output)
        self.assertIn("Qq structural checks skipped", output)
        self.assertIn("dry run", output)

    def test_missing_file_returns_two(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["huami", "/nonexistent/file.fw"])
        self.assertEqual(code, 2)
        self.assertIn("error:", err.getvalue())


if __name__ == "__main__":
    unittest.main()

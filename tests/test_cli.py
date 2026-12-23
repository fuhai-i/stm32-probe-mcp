"""CLI argument/error-path tests that exit before starting the stdio server."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stm32_probe_mcp import __version__

from tests.support import FIXTURE_ELF, REPO_ROOT, subprocess_env


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "stm32_probe_mcp", *args],
        cwd=str(REPO_ROOT),
        env=subprocess_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )


class CliTests(unittest.TestCase):
    def test_version(self) -> None:
        completed = run_cli("--version")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), f"stm32-probe-mcp {__version__}")
        self.assertEqual(completed.stderr, "")

    def test_help_documents_backends_and_mock_default(self) -> None:
        completed = run_cli("--help")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for text in ("--backend", "--elf", "--target", "--frequency", "--probe-id", "default: mock"):
            self.assertIn(text, completed.stdout)

    def test_pyocd_requires_an_elf(self) -> None:
        completed = run_cli("--backend", "pyocd")
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, "")
        self.assertIn("--elf is required with --backend pyocd", completed.stderr)

    def test_missing_elf_is_a_clean_error(self) -> None:
        completed = run_cli("--backend", "mock", "--elf", "does-not-exist.elf")
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, "")
        self.assertIn("stm32-probe-mcp: error:", completed.stderr)
        self.assertIn("cannot open ELF file", completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)

    def test_invalid_frequency_is_rejected_by_argparse(self) -> None:
        for value in ("0", "-5", "999", "50000001", "fast"):
            with self.subTest(value=value):
                completed = run_cli("--frequency", value)
                self.assertEqual(completed.returncode, 2)
                self.assertIn("frequency", completed.stderr)
                self.assertEqual(completed.stdout, "")

    def test_foreign_non_elf_file_is_rejected_before_serving(self) -> None:
        # A foreign (non-ELF) file with the mock backend fails before serving.
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as directory:
            bad = Path(directory) / "foreign.bin"
            bad.write_bytes(b"not an elf")
            completed = run_cli("--backend", "mock", "--elf", str(bad))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("not a valid ELF file", completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)
        self.assertTrue(FIXTURE_ELF.is_file())


if __name__ == "__main__":
    unittest.main()

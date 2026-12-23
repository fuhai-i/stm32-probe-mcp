"""Shared paths and helpers for the test suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from stm32_probe_mcp.backends import MockBackend
from stm32_probe_mcp.elf import ElfSymbols
from stm32_probe_mcp.service import ProbeService

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
FIXTURE_ELF = SRC_DIR / "stm32_probe_mcp" / "fixtures" / "demo_firmware.elf"


def triangle(tick: int) -> int:
    phase = tick % 40
    if phase <= 20:
        return 25 * phase
    return 25 * (40 - phase)


def load_symbols() -> ElfSymbols:
    return ElfSymbols.from_file(FIXTURE_ELF)


def make_service() -> tuple[ProbeService, MockBackend]:
    symbols = load_symbols()
    backend = MockBackend(symbols)
    return ProbeService(symbols, backend), backend


def subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    return env


def python_argv(*args: str) -> list[str]:
    return [sys.executable, *args]

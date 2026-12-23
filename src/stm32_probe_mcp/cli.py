"""Command line entry point: run the read-only MCP stdio server."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .backends import MockBackend, PyocdBackend
from .elf import ElfSymbols
from .errors import ProbeError
from .server import create_server
from .service import ProbeService

MIN_FREQUENCY_HZ = 1_000
MAX_FREQUENCY_HZ = 50_000_000
DEFAULT_TARGET = "stm32f103rc"
DEFAULT_FREQUENCY_HZ = 1_000_000


def _bundled_fixture() -> Path:
    return Path(__file__).resolve().parent / "fixtures" / "demo_firmware.elf"


def _frequency(value: str) -> int:
    try:
        parsed = int(value, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("frequency must be an integer number of Hz") from exc
    if not MIN_FREQUENCY_HZ <= parsed <= MAX_FREQUENCY_HZ:
        raise argparse.ArgumentTypeError(
            f"frequency must be between {MIN_FREQUENCY_HZ} and {MAX_FREQUENCY_HZ} Hz"
        )
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stm32-probe-mcp",
        description=(
            "Read-only MCP stdio server for inspecting STM32 firmware variables "
            "through ELF symbols. The default backend is a deterministic mock "
            "that never touches hardware. Pass --backend pyocd to opt in to a "
            "real ST-Link/SWD probe."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--backend",
        choices=("mock", "pyocd"),
        default="mock",
        help="memory backend (default: mock; pyocd is the explicit hardware opt-in)",
    )
    parser.add_argument(
        "--elf",
        type=Path,
        default=None,
        help=(
            "firmware ELF with a .symtab symbol table; mock defaults to the "
            "bundled demo fixture, pyocd requires this option"
        ),
    )
    parser.add_argument(
        "--target",
        default=DEFAULT_TARGET,
        help=f"pyOCD target name for --backend pyocd (default: {DEFAULT_TARGET}); ignored by mock",
    )
    parser.add_argument(
        "--frequency",
        type=_frequency,
        default=DEFAULT_FREQUENCY_HZ,
        help=(
            "SWD clock in Hz for --backend pyocd "
            f"({MIN_FREQUENCY_HZ}..{MAX_FREQUENCY_HZ}, default {DEFAULT_FREQUENCY_HZ}); "
            "ignored by mock"
        ),
    )
    parser.add_argument(
        "--probe-id",
        default=None,
        help="optional pyOCD probe unique-id substring when several probes are attached",
    )
    return parser


def _resolve_elf(args: argparse.Namespace) -> Path:
    if args.elf is not None:
        return args.elf
    if args.backend == "pyocd":
        raise ProbeError(
            "--elf is required with --backend pyocd: pass the ELF of the firmware "
            "that is running on the target"
        )
    fixture = _bundled_fixture()
    if not fixture.is_file():
        raise ProbeError(f"bundled demo fixture is missing: {fixture}")
    return fixture


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        elf_path = _resolve_elf(args)
        symbols = ElfSymbols.from_file(elf_path)
        if args.backend == "mock":
            backend = MockBackend(symbols)
        else:
            backend = PyocdBackend(
                target=args.target,
                frequency=args.frequency,
                probe_id=args.probe_id,
            )
    except ProbeError as exc:
        print(f"stm32-probe-mcp: error: {exc}", file=sys.stderr)
        return 2

    service = ProbeService(symbols, backend)
    server = create_server(service)
    try:
        server.run(transport="stdio")
    except KeyboardInterrupt:
        return 0
    finally:
        backend.close()
    return 0

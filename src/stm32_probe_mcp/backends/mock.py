"""Deterministic mock backend for the bundled demo fixture (no hardware access)."""

from __future__ import annotations

import math
import struct
import threading
from typing import Any

from ..elf import ADDRESS_SPACE_SIZE, ElfSymbols
from ..errors import InvalidArgumentError, MockFixtureError

# struct formats double as the expected symbol sizes checked against the ELF.
SIMULATED_FORMATS: dict[str, str] = {
    "g_pos": "<i",
    "g_err": "<i",
    "g_base": "<i",
    "g_kp": "<i",
    "g_lost": "<I",
    "g_flags": "<B",
    "g_pwm": "<h",
    "g_temp": "<f",
    "g_history": "<16B",
}


def _triangle(tick: int) -> int:
    """0, 25, ..., 500, 475, ..., 25, 0, ... with a period of 40 ticks."""
    phase = tick % 40
    if phase <= 20:
        return 25 * phase
    return 25 * (40 - phase)


def render_mock_symbol(name: str, tick: int) -> bytes:
    """Encode one simulated variable at logical tick ``tick`` as little-endian bytes."""
    if name == "g_pos":
        return struct.pack("<i", _triangle(tick))
    if name == "g_err":
        return struct.pack("<i", _triangle(tick) - 250)
    if name == "g_base":
        return struct.pack("<i", 120)
    if name == "g_kp":
        return struct.pack("<i", 3)
    if name == "g_lost":
        return struct.pack("<I", tick // 4)
    if name == "g_flags":
        return struct.pack("<B", tick & 0x07)
    if name == "g_pwm":
        return struct.pack("<h", int((_triangle(tick) - 250) * 3 / 4))
    if name == "g_temp":
        return struct.pack("<f", 25.0 + 2.0 * math.sin(tick * 0.25))
    if name == "g_history":
        return bytes((tick + 7 * i) & 0xFF for i in range(16))
    raise KeyError(name)


class MockBackend:
    """Simulates the demo firmware deterministically; never opens a probe.

    Logical time is a tick counter. Each successful ``read`` advances the tick
    by one, so all bytes returned by one read belong to the same simulated
    state and repeated reads produce a reproducible sequence. Bytes not covered
    by a simulated variable come from the ELF load image (for example the const
    ``g_lut`` table) or are zero.
    """

    backend_name = "mock"
    is_mock = True

    def __init__(self, symbols: ElfSymbols) -> None:
        self._symbols = symbols
        self._tick = 0
        self._lock = threading.Lock()
        self._simulated: list[tuple[str, int, int]] = []
        missing: list[str] = []
        for name, fmt in SIMULATED_FORMATS.items():
            symbol = symbols.find(name)
            expected_size = struct.calcsize(fmt)
            if symbol is None or symbol.size != expected_size:
                missing.append(f"{name} (expected {expected_size} bytes)")
                continue
            self._simulated.append((name, symbol.address, symbol.size))
        if missing:
            raise MockFixtureError(
                "the mock backend only simulates the bundled demo fixture; "
                "this ELF does not match it (missing or resized: "
                + ", ".join(missing)
                + "). Use --elf src/stm32_probe_mcp/fixtures/demo_firmware.elf "
                "for mock mode, or --backend pyocd for your own firmware."
            )

    def read(self, address: int, length: int) -> bytes:
        if not isinstance(length, int) or isinstance(length, bool) or length < 1:
            raise InvalidArgumentError("length must be a positive integer")
        if not isinstance(address, int) or address < 0 or address + length > ADDRESS_SPACE_SIZE:
            raise InvalidArgumentError("read range must fit in the 32-bit address space")

        with self._lock:
            tick = self._tick
            data = bytearray(self._symbols.read_initial(address, length))
            end = address + length
            for name, symbol_address, symbol_size in self._simulated:
                symbol_end = symbol_address + symbol_size
                overlap_start = max(address, symbol_address)
                overlap_end = min(end, symbol_end)
                if overlap_start >= overlap_end:
                    continue
                block = render_mock_symbol(name, tick)
                offset = overlap_start - symbol_address
                data[overlap_start - address : overlap_end - address] = block[
                    offset : offset + (overlap_end - overlap_start)
                ]
            self._tick += 1
            return bytes(data)

    def status(self) -> dict[str, Any]:
        return {
            "backend": "mock",
            "mode": "mock",
            "is_mock": True,
            "target": "mock-demo",
            "notice": "MOCK: simulated values from deterministic tick-based model; no hardware was accessed.",
        }

    def describe(self) -> dict[str, Any]:
        return self.status()

    def close(self) -> None:
        return None

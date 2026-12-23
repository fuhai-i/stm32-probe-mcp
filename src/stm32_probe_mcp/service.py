"""Validated, read-only operations shared by the MCP tools and the tests."""

from __future__ import annotations

import struct
import time
from typing import Any

from .backends.base import MemoryBackend
from .elf import ADDRESS_SPACE_SIZE, ElfSymbols, Symbol
from .errors import InvalidArgumentError, ProbeError, UnknownSymbolError

# Format name -> (struct format for one little-endian element, width in bytes).
# "hex" has width 1 and renders every byte as its own "0xNN" string.
FORMATS: dict[str, tuple[str | None, int]] = {
    "uint8": ("<B", 1),
    "int8": ("<b", 1),
    "uint16": ("<H", 2),
    "int16": ("<h", 2),
    "uint32": ("<I", 4),
    "int32": ("<i", 4),
    "float32": ("<f", 4),
    "hex": (None, 1),
}
NUMERIC_FORMATS: tuple[str, ...] = tuple(f for f in FORMATS if f != "hex")
FORMAT_NAMES: tuple[str, ...] = tuple(FORMATS)

MAX_LIST_LIMIT = 200
DEFAULT_LIST_LIMIT = 50
MAX_READ_BYTES = 256
DEFAULT_READ_BYTES = 16
MAX_SYMBOL_ELEMENTS = 256
DEFAULT_SYMBOL_ELEMENTS = 64
MAX_SAMPLE_DURATION_MS = 10_000
MAX_SAMPLE_PERIOD_MS = 60_000
MAX_SAMPLES = 1000
DEFAULT_SAMPLE_PERIOD_MS = 100
DEFAULT_SAMPLE_DURATION_MS = 1000


def _require_int(name: str, value: Any, minimum: int, maximum: int | None = None) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise InvalidArgumentError(f"{name} must be an integer, got {type(value).__name__}")
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise InvalidArgumentError(f"{name} must be >= {minimum}, got {value}")
        raise InvalidArgumentError(
            f"{name} must be between {minimum} and {maximum}, got {value}"
        )
    return value


def _format_spec(format_name: Any, *, numeric_only: bool = False) -> tuple[str, str | None, int]:
    if not isinstance(format_name, str):
        raise InvalidArgumentError(
            f"format must be a string; choose one of: {', '.join(FORMAT_NAMES)}"
        )
    key = format_name.strip().lower()
    if key not in FORMATS:
        raise InvalidArgumentError(
            f"unsupported format {format_name!r}; choose one of: {', '.join(FORMAT_NAMES)}"
        )
    if numeric_only and key == "hex":
        raise InvalidArgumentError(
            "sample_symbol supports numeric formats only "
            f"({', '.join(NUMERIC_FORMATS)}); use read_symbol for hex"
        )
    struct_format, width = FORMATS[key]
    return key, struct_format, width


def _decode(raw: bytes, format_name: str, count: int) -> list[Any]:
    if format_name == "hex":
        return [f"0x{byte:02x}" for byte in raw]
    struct_format, width = FORMATS[format_name]
    assert struct_format is not None
    return [
        struct.unpack_from(struct_format, raw, index * width)[0]
        for index in range(count)
    ]


def _parse_address(value: Any) -> int:
    if isinstance(value, bool):
        raise InvalidArgumentError("address must be an integer or a '0x...' hex string")
    if isinstance(value, int):
        address = value
    elif isinstance(value, str):
        text = value.strip()
        try:
            if text.lower().startswith("0x"):
                address = int(text, 16)
            else:
                address = int(text, 10)
        except ValueError as exc:
            raise InvalidArgumentError(
                f"invalid address {value!r}; pass an integer or a decimal/'0x...' hex string "
                "(for example 0x20000008)"
            ) from exc
    else:
        raise InvalidArgumentError(
            "address must be an integer or a '0x...' hex string, got "
            f"{type(value).__name__}"
        )
    if not 0 <= address < ADDRESS_SPACE_SIZE:
        raise InvalidArgumentError(
            f"address 0x{address:x} does not fit in the 32-bit address space"
        )
    return address


def _status_from(backend: MemoryBackend) -> dict[str, Any]:
    status = dict(backend.status())
    status["read_only"] = True
    return status


class ProbeService:
    """Turns validated arguments into backend reads and JSON-serializable results."""

    def __init__(self, symbols: ElfSymbols, backend: MemoryBackend) -> None:
        self.symbols = symbols
        self.backend = backend

    # -- helpers ---------------------------------------------------------------

    def _symbol(self, name: Any) -> Symbol:
        if not isinstance(name, str) or not name:
            raise InvalidArgumentError("symbol must be a non-empty string")
        symbol = self.symbols.find(name)
        if symbol is None:
            raise UnknownSymbolError(
                f"unknown symbol {name!r}: it is not an allocated data object in "
                f"{self.symbols.path.name}. Use list_symbols to see available names."
            )
        return symbol

    def _read_exact(self, address: int, length: int) -> bytes:
        raw = self.backend.read(address, length)
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise ProbeError(
                f"backend {self.backend.backend_name!r} returned "
                f"{type(raw).__name__} instead of bytes"
            )
        data = bytes(raw)
        if len(data) != length:
            raise ProbeError(
                f"backend {self.backend.backend_name!r} returned {len(data)} bytes "
                f"for a {length}-byte request"
            )
        return data

    # -- MCP operations --------------------------------------------------------

    def probe_info(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "elf": str(self.symbols.path),
            "symbol_count": len(self.symbols),
        }
        info.update(self.backend.describe())
        info["read_only"] = True
        return info

    def list_symbols(self, query: str = "", limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
        if not isinstance(query, str):
            raise InvalidArgumentError("query must be a string (empty lists all symbols)")
        limit_value = _require_int("limit", limit, 1, MAX_LIST_LIMIT)
        needle = query.lower()
        matches = [symbol for symbol in self.symbols if needle in symbol.name.lower()]
        page = matches[:limit_value]
        return {
            "query": query,
            "total_matches": len(matches),
            "returned": len(page),
            "limit": limit_value,
            "truncated": len(matches) > len(page),
            "symbols": [symbol.to_dict() for symbol in page],
            **_status_from(self.backend),
        }

    def read_symbol(
        self,
        symbol: str,
        format: str = "uint32",
        length: int | None = None,
    ) -> dict[str, Any]:
        target = self._symbol(symbol)
        fmt, _struct_format, width = _format_spec(format)
        available = target.size // width
        if available < 1:
            raise InvalidArgumentError(
                f"symbol {target.name!r} is {target.size} byte(s); format {fmt!r} "
                f"needs {width} byte(s) per element. Use a narrower format "
                "(uint8, int8, or hex)."
            )
        if length is None:
            count = min(available, DEFAULT_SYMBOL_ELEMENTS)
        else:
            count = _require_int("length", length, 1, MAX_SYMBOL_ELEMENTS)
            if count > available:
                raise InvalidArgumentError(
                    f"length {count} exceeds the {available} element(s) available in "
                    f"symbol {target.name!r} for format {fmt!r} "
                    f"({target.size} bytes / {width} byte(s) per element)"
                )
        raw = self._read_exact(target.address, count * width)
        return {
            "symbol": target.name,
            "address": target.address_hex,
            "symbol_size": target.size,
            "format": fmt,
            "length": count,
            "bytes_read": count * width,
            "available_elements": available,
            "truncated": count < available,
            "ignored_trailing_bytes": target.size - available * width,
            "values": _decode(raw, fmt, count),
            "raw_hex": raw.hex(),
            **_status_from(self.backend),
        }

    def read_memory(self, address: int | str, length: int = DEFAULT_READ_BYTES) -> dict[str, Any]:
        parsed = _parse_address(address)
        length_value = _require_int("length", length, 1, MAX_READ_BYTES)
        if parsed + length_value > ADDRESS_SPACE_SIZE:
            raise InvalidArgumentError(
                f"read of {length_value} byte(s) at 0x{parsed:08x} crosses the end of "
                "the 32-bit address space"
            )
        raw = self._read_exact(parsed, length_value)
        padded = raw + b"\x00" * ((-len(raw)) % 4)
        words = [
            f"0x{struct.unpack_from('<I', padded, offset)[0]:08x}"
            for offset in range(0, len(padded), 4)
        ]
        return {
            "address": f"0x{parsed:08x}",
            "length": length_value,
            "hex": raw.hex(),
            "words": words,
            "words_little_endian": True,
            "padded_bytes": (-len(raw)) % 4,
            **_status_from(self.backend),
        }

    def sample_symbol(
        self,
        symbol: str,
        format: str = "uint32",
        period_ms: int = DEFAULT_SAMPLE_PERIOD_MS,
        duration_ms: int = DEFAULT_SAMPLE_DURATION_MS,
    ) -> dict[str, Any]:
        target = self._symbol(symbol)
        fmt, struct_format, width = _format_spec(format, numeric_only=True)
        assert struct_format is not None
        if target.size < width:
            raise InvalidArgumentError(
                f"symbol {target.name!r} is {target.size} byte(s); format {fmt!r} "
                f"needs {width} byte(s) for its first element. Use a narrower format."
            )
        period_value = _require_int("period_ms", period_ms, 1, MAX_SAMPLE_PERIOD_MS)
        duration_value = _require_int("duration_ms", duration_ms, 1, MAX_SAMPLE_DURATION_MS)

        period_s = period_value / 1000.0
        start = time.monotonic()
        deadline = start + duration_value / 1000.0
        timestamps_ms: list[float] = []
        values: list[int | float] = []
        next_sample_time = start
        index = 0
        while index < MAX_SAMPLES:
            if index > 0:
                now = time.monotonic()
                # Sleep until the next slot. OS timers (notably the 15.625 ms
                # monotonic clock on Windows) can return early or late, so loop
                # until the target or the overall deadline, whichever is first.
                while now < next_sample_time and now < deadline:
                    time.sleep(max(0.0, min(next_sample_time, deadline) - now))
                    now = time.monotonic()
                if now >= deadline:
                    break
            timestamps_ms.append(round((time.monotonic() - start) * 1000.0, 3))
            raw = self._read_exact(target.address, width)
            values.append(struct.unpack_from(struct_format, raw, 0)[0])
            index += 1
            now = time.monotonic()
            # Fixed-rate slots anchored at the start. If a slow read made us
            # miss slots, skip them instead of bursting reads to catch up.
            next_sample_time = start + index * period_s
            if next_sample_time <= now:
                next_sample_time = start + (int((now - start) / period_s) + 1) * period_s

        elapsed_ms = round((time.monotonic() - start) * 1000.0, 3)
        return {
            "symbol": target.name,
            "address": target.address_hex,
            "symbol_size": target.size,
            "format": fmt,
            "period_ms": period_value,
            "duration_ms": duration_value,
            "elapsed_ms": elapsed_ms,
            "sample_cap": MAX_SAMPLES,
            "sample_cap_reached": len(values) >= MAX_SAMPLES,
            "count": len(values),
            "timestamps_ms": timestamps_ms,
            "values": values,
            "summary": {
                "count": len(values),
                "min": min(values),
                "max": max(values),
                "first": values[0],
                "last": values[-1],
            },
            **_status_from(self.backend),
        }

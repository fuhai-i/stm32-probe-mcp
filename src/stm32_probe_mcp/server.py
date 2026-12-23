"""MCP stdio server exposing exactly five read-only tools via the official SDK."""

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import __version__
from .service import (
    DEFAULT_LIST_LIMIT,
    DEFAULT_READ_BYTES,
    DEFAULT_SAMPLE_DURATION_MS,
    DEFAULT_SAMPLE_PERIOD_MS,
    MAX_LIST_LIMIT,
    MAX_READ_BYTES,
    MAX_SAMPLE_DURATION_MS,
    MAX_SAMPLE_PERIOD_MS,
    ProbeService,
)

ValueFormat = Literal[
    "uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "hex"
]
SampleFormat = Literal[
    "uint8", "int8", "uint16", "int16", "uint32", "int32", "float32"
]

_READ_ONLY_TOOL = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

INSTRUCTIONS = (
    "Read-only inspection of STM32 firmware variables through ELF symbols and "
    "target memory. Tools never write, flash, reset or halt the target. "
    "The default mock backend returns deterministic simulated values and does "
    "not touch hardware (responses say backend='mock', is_mock=true). The pyocd "
    "backend attaches read-only over ST-Link/SWD and is not hardware-validated "
    "in v0.1.0. Call probe_info first to see which backend is active."
)


def create_server(service: ProbeService) -> FastMCP:
    """Build the FastMCP server around an already constructed service."""
    mcp = FastMCP(
        "stm32-probe-mcp",
        instructions=INSTRUCTIONS,
        log_level="WARNING",
    )
    # FastMCP does not take a version argument in mcp 1.27.x; its low-level
    # server otherwise reports None (the SDK falls back to its own version).
    mcp._mcp_server.version = __version__

    @mcp.tool(annotations=_READ_ONLY_TOOL, title="Probe info")
    def probe_info() -> dict[str, Any]:
        """Report backend, mode, target, ELF path, loaded symbol count, is_mock and read_only.

        The mock backend is simulated and never accesses hardware. The pyocd
        backend connects lazily, so this call may open the debug probe; if
        pyOCD is missing or no probe is found it returns a tool error explaining
        what to check. Use list_symbols or read_symbol in mock mode for demos.
        """
        return service.probe_info()

    @mcp.tool(annotations=_READ_ONLY_TOOL, title="List firmware symbols")
    def list_symbols(
        query: str = "",
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> dict[str, Any]:
        """List allocated data symbols (variables) from the firmware ELF symbol table.

        `query` is a case-insensitive substring filter; empty lists everything.
        `limit` is 1..200 (default 50). Each entry has name, address (hex string),
        size in bytes, ELF type, section and binding. Only STT_OBJECT symbols
        with a non-zero size at an allocated address are included; functions and
        debug-only symbols are excluded. Addresses come from the ELF, never from
        guesses. This tool reads no target memory and does not connect a probe.
        """
        return service.list_symbols(query=query, limit=limit)

    @mcp.tool(annotations=_READ_ONLY_TOOL, title="Read firmware variable")
    def read_symbol(
        symbol: str,
        format: ValueFormat = "uint32",
        length: int | None = None,
    ) -> dict[str, Any]:
        """Read a named ELF data symbol from target memory as typed values.

        `format` is one of uint8, int8, uint16, int16, uint32, int32, float32 or
        hex. Values are little-endian; "hex" returns one "0xNN" string per byte.
        `length` is the number of elements: by default all available elements up
        to 64; an explicit length must be 1..256 and fit inside the symbol. The
        symbol must be at least one element wide. If the symbol size is not a
        multiple of the element width, trailing bytes are ignored and reported
        in ignored_trailing_bytes. Returns address, values, raw_hex, backend and
        is_mock (mock mode = simulated data).
        """
        return service.read_symbol(symbol=symbol, format=format, length=length)

    @mcp.tool(annotations=_READ_ONLY_TOOL, title="Read raw memory")
    def read_memory(
        address: int | str,
        length: int = DEFAULT_READ_BYTES,
    ) -> dict[str, Any]:
        """Read raw target memory at a 32-bit address.

        `address` accepts an integer or a decimal/"0x..." hex string. `length`
        is 1..256 bytes (default 16); values outside that range are rejected.
        Returns lowercase hex bytes and 32-bit little-endian words (the last
        word is zero-padded when length is not a multiple of 4, see padded_bytes).
        Addresses are not checked against the ELF memory map; on hardware an
        unmapped address surfaces the probe's read error. In mock mode bytes come
        from the fixture ELF image with the simulated variables overlaid.
        """
        return service.read_memory(address=address, length=length)

    @mcp.tool(annotations=_READ_ONLY_TOOL, title="Sample firmware variable")
    def sample_symbol(
        symbol: str,
        format: SampleFormat = "uint32",
        period_ms: int = DEFAULT_SAMPLE_PERIOD_MS,
        duration_ms: int = DEFAULT_SAMPLE_DURATION_MS,
    ) -> dict[str, Any]:
        """Sample the first element of a symbol repeatedly for a bounded time.

        `period_ms` is 1..60000 (default 100); `duration_ms` is 1..10000
        (default 1000). At most 1000 samples are taken. Only numeric formats are
        accepted (no hex). Arrays are sampled at element 0 only. Returns
        timestamps_ms relative to the first read, values, summary
        {count,min,max,first,last}, elapsed_ms and sample_cap_reached. The call
        blocks until the duration ends (or the cap is reached), then returns;
        there are no background loops. Timing is software-scheduled, so this is
        not a logic analyzer and jitter on Windows is significant.
        """
        return service.sample_symbol(
            symbol=symbol,
            format=format,
            period_ms=period_ms,
            duration_ms=duration_ms,
        )

    return mcp

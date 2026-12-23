"""Real MCP protocol integration tests over stdio (mock backend, no hardware).

A server subprocess is launched with the installed ``mcp`` client library,
initialized, and driven through ``list_tools`` / ``call_tool``. Nothing here
mocks the transport or the protocol.
"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from stm32_probe_mcp import __version__
from tests.support import FIXTURE_ELF, REPO_ROOT, subprocess_env, triangle

EXPECTED_TOOLS = [
    "probe_info",
    "list_symbols",
    "read_symbol",
    "read_memory",
    "sample_symbol",
]


@asynccontextmanager
async def mcp_session(*server_args: str):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "stm32_probe_mcp", *server_args],
        env=subprocess_env(),
        cwd=str(REPO_ROOT),
        encoding="utf-8",
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await asyncio.wait_for(session.initialize(), timeout=30)
            yield session, init


async def call(session: ClientSession, name: str, arguments: dict[str, Any]):
    return await asyncio.wait_for(session.call_tool(name, arguments), timeout=30)


def payload(result) -> dict[str, Any]:
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


def error_text(result) -> str:
    return "\n".join(getattr(item, "text", "") for item in result.content)


class McpStdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_initialize_list_tools_and_annotations(self) -> None:
        async with mcp_session("--backend", "mock", "--elf", str(FIXTURE_ELF)) as (session, init):
            self.assertEqual(init.serverInfo.name, "stm32-probe-mcp")
            self.assertEqual(init.serverInfo.version, __version__)

            tools = (await asyncio.wait_for(session.list_tools(), timeout=30)).tools
            self.assertEqual([tool.name for tool in tools], EXPECTED_TOOLS)
            for tool in tools:
                with self.subTest(tool=tool.name):
                    self.assertTrue(tool.description)
                    self.assertIsNotNone(tool.annotations)
                    self.assertIs(tool.annotations.readOnlyHint, True)
                    self.assertIs(tool.annotations.destructiveHint, False)
                    self.assertIs(tool.annotations.idempotentHint, True)
                    self.assertIs(tool.annotations.openWorldHint, False)

            for forbidden in ("write", "flash", "reset", "halt", "erase"):
                self.assertFalse(any(forbidden in tool.name for tool in tools))

            by_name = {tool.name: tool for tool in tools}
            read_symbol_schema = by_name["read_symbol"].inputSchema
            self.assertEqual(read_symbol_schema["required"], ["symbol"])
            self.assertIn("format", read_symbol_schema["properties"])
            self.assertIn("uint32", read_symbol_schema["properties"]["format"]["enum"])
            self.assertIn("symbol", by_name["sample_symbol"].inputSchema["properties"])
            self.assertIn("address", by_name["read_memory"].inputSchema["properties"])
            self.assertEqual(by_name["read_memory"].inputSchema["required"], ["address"])

    async def test_mock_tools_end_to_end(self) -> None:
        async with mcp_session("--backend", "mock", "--elf", str(FIXTURE_ELF)) as (session, _init):
            info = payload(await call(session, "probe_info", {}))
            self.assertEqual(info["backend"], "mock")
            self.assertEqual(info["mode"], "mock")
            self.assertIs(info["is_mock"], True)
            self.assertIs(info["read_only"], True)
            self.assertEqual(info["target"], "mock-demo")
            self.assertEqual(info["symbol_count"], 10)
            self.assertIn("MOCK", info["notice"])
            self.assertEqual(Path(info["elf"]).resolve(), FIXTURE_ELF.resolve())

            listing = payload(await call(session, "list_symbols", {"query": "g_", "limit": 3}))
            self.assertEqual(listing["total_matches"], 10)
            self.assertEqual(listing["returned"], 3)
            self.assertTrue(listing["truncated"])
            self.assertEqual(listing["is_mock"], True)

            pos_entry = payload(await call(session, "list_symbols", {"query": "G_POS"}))["symbols"][0]
            self.assertEqual(pos_entry["name"], "g_pos")
            self.assertEqual(pos_entry["size"], 4)
            self.assertEqual(pos_entry["type"], "OBJECT")
            self.assertTrue(pos_entry["address"].startswith("0x"))

            # First target read of the session -> mock tick 0.
            read = payload(await call(session, "read_symbol", {"symbol": "g_pos", "format": "int32"}))
            self.assertEqual(read["values"], [0])
            self.assertEqual(read["address"], pos_entry["address"])
            self.assertEqual(read["format"], "int32")
            self.assertEqual(read["raw_hex"], "00000000")
            self.assertIs(read["is_mock"], True)
            self.assertIs(read["read_only"], True)

            # Tick 1: g_history[i] = (1 + 7*i) & 0xFF.
            history = payload(
                await call(
                    session,
                    "read_symbol",
                    {"symbol": "g_history", "format": "uint8", "length": 4},
                )
            )
            self.assertEqual(history["values"], [1, 8, 15, 22])
            self.assertEqual(history["raw_hex"], "01080f16")
            self.assertTrue(history["truncated"])
            self.assertEqual(history["available_elements"], 16)

            # Tick 2: g_pos = 50 (0x32), g_history[0] = 2. The read spans both.
            memory = payload(
                await call(session, "read_memory", {"address": pos_entry["address"], "length": 5})
            )
            self.assertEqual(memory["address"], pos_entry["address"])
            self.assertEqual(memory["length"], 5)
            self.assertEqual(memory["hex"], "3200000002")
            self.assertEqual(memory["words"], ["0x00000032", "0x00000002"])
            self.assertEqual(memory["padded_bytes"], 3)

            # Tick 3: sample g_pos; values must be consecutive mock ticks.
            sampling = payload(
                await call(
                    session,
                    "sample_symbol",
                    {"symbol": "g_pos", "format": "int32", "period_ms": 20, "duration_ms": 80},
                )
            )
            count = sampling["count"]
            self.assertGreaterEqual(count, 1)
            self.assertLessEqual(count, 80 // 20 + 1)
            expected = [triangle(3 + index) for index in range(count)]
            self.assertEqual(sampling["values"], expected)
            self.assertEqual(len(sampling["timestamps_ms"]), count)
            self.assertEqual(
                sampling["summary"],
                {
                    "count": count,
                    "min": min(expected),
                    "max": max(expected),
                    "first": expected[0],
                    "last": expected[-1],
                },
            )
            stamps = sampling["timestamps_ms"]
            self.assertLess(stamps[0], 50.0)
            self.assertTrue(all(b >= a for a, b in zip(stamps, stamps[1:])))
            self.assertLessEqual(stamps[-1], 80.0 + 50.0)
            self.assertLess(sampling["elapsed_ms"], 2000.0)
            self.assertFalse(sampling["sample_cap_reached"])
            self.assertIs(sampling["is_mock"], True)

    async def test_tool_errors_are_reported_and_session_stays_usable(self) -> None:
        async with mcp_session("--backend", "mock", "--elf", str(FIXTURE_ELF)) as (session, _init):
            info = payload(await call(session, "probe_info", {}))
            address = next(
                symbol["address"]
                for symbol in payload(await call(session, "list_symbols", {"query": "g_pos"}))["symbols"]
            )

            too_long = await call(session, "read_memory", {"address": address, "length": 257})
            self.assertTrue(too_long.isError)
            self.assertIn("256", error_text(too_long))

            zero_length = await call(session, "read_symbol", {"symbol": "g_pos", "length": 0})
            self.assertTrue(zero_length.isError)
            self.assertIn("length", error_text(zero_length))

            unknown = await call(session, "read_symbol", {"symbol": "definitely_missing"})
            self.assertTrue(unknown.isError)
            self.assertIn("unknown symbol", error_text(unknown))
            self.assertIn("list_symbols", error_text(unknown))

            bad_format = await call(session, "read_symbol", {"symbol": "g_pos", "format": "float64"})
            self.assertTrue(bad_format.isError)

            too_small = await call(session, "read_symbol", {"symbol": "g_flags", "format": "uint32"})
            self.assertTrue(too_small.isError)
            self.assertIn("narrower format", error_text(too_small))

            too_long_duration = await call(
                session, "sample_symbol", {"symbol": "g_pos", "duration_ms": 10001}
            )
            self.assertTrue(too_long_duration.isError)
            self.assertIn("10000", error_text(too_long_duration))

            # Failed calls never reached the mock memory, so the tick is still 0.
            still_alive = payload(await call(session, "read_symbol", {"symbol": "g_pos", "format": "int32"}))
            self.assertEqual(still_alive["values"], [0])
            after = payload(await call(session, "probe_info", {}))
            self.assertEqual(after["backend"], info["backend"])
            self.assertEqual(after["symbol_count"], info["symbol_count"])

    async def test_default_backend_and_elf_are_mock(self) -> None:
        async with mcp_session() as (session, _init):
            info = payload(await call(session, "probe_info", {}))
            self.assertEqual(info["backend"], "mock")
            self.assertIs(info["is_mock"], True)
            self.assertEqual(info["symbol_count"], 10)
            self.assertEqual(Path(info["elf"]).resolve(), FIXTURE_ELF.resolve())
            listed = payload(await call(session, "list_symbols", {}))
            self.assertEqual(listed["total_matches"], 10)
            self.assertEqual(
                {symbol["name"] for symbol in listed["symbols"]},
                {
                    "g_pos",
                    "g_err",
                    "g_base",
                    "g_kp",
                    "g_lost",
                    "g_flags",
                    "g_pwm",
                    "g_temp",
                    "g_history",
                    "g_lut",
                },
            )


if __name__ == "__main__":
    unittest.main()

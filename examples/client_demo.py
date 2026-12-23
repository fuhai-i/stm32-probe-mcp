"""Minimal MCP stdio client demo for stm32-probe-mcp (mock backend).

Run from the repository root (from source, no install needed):

    PowerShell:  $env:PYTHONPATH = "src"; python examples/client_demo.py
    bash:        PYTHONPATH=src python examples/client_demo.py

The script starts the server as a subprocess, initializes a real MCP session,
lists the tools and calls each of them against the deterministic mock backend.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def main() -> int:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("PYTHONUTF8", "1")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "stm32_probe_mcp", "--backend", "mock"],
        env=env,
        cwd=str(ROOT),
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"server: {init.serverInfo.name} {init.serverInfo.version}")
            tools = await session.list_tools()
            print("tools: " + ", ".join(tool.name for tool in tools.tools))

            calls = [
                ("probe_info", {}),
                ("list_symbols", {"query": "g_", "limit": 5}),
                ("read_symbol", {"symbol": "g_pos", "format": "int32"}),
                ("read_symbol", {"symbol": "g_temp", "format": "float32"}),
                ("read_memory", {"address": "0x08000014", "length": 8}),
                (
                    "sample_symbol",
                    {
                        "symbol": "g_pos",
                        "format": "int32",
                        "period_ms": 100,
                        "duration_ms": 500,
                    },
                ),
            ]
            for name, arguments in calls:
                result = await session.call_tool(name, arguments)
                print(f"\n--- {name} {json.dumps(arguments, ensure_ascii=False)}")
                if result.isError:
                    text = " ".join(getattr(item, "text", "") for item in result.content)
                    print(f"ERROR: {text}")
                    continue
                data = result.structuredContent
                if data is None:
                    data = json.loads(result.content[0].text)
                print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

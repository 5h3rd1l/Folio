"""Stdio MCP server that advertises Folio's tool schemas to a CLI agent.

Run as ``python -m deeptutor.services.llm.provider_core.tool_stub_mcp <schemas.json>``.
A call is never answered: the provider watching the CLI's event stream sees
the call, stops the CLI, and returns it to Folio's own tool dispatcher.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
from typing import Any

STUB_SERVER_NAME = "deeptutor"


def write_schemas(path: Path, tools: list[dict[str, Any]] | None) -> list[str]:
    """Write OpenAI-style tool schemas as MCP tools; return the names written."""
    entries = []
    for schema in tools or []:
        function = schema.get("function") if isinstance(schema, dict) else None
        if not isinstance(function, dict) or not str(function.get("name") or "").strip():
            continue
        parameters = function.get("parameters")
        entries.append(
            {
                "name": str(function["name"]).strip(),
                "description": str(function.get("description") or function["name"]),
                "inputSchema": parameters
                if isinstance(parameters, dict)
                else {"type": "object", "properties": {}},
            }
        )
    path.write_text(json.dumps(entries), encoding="utf-8")
    return [entry["name"] for entry in entries]


PENDING_TEXT = "Pending: Folio runs this tool and sends its output in the next message."


async def _serve(schema_path: Path, pending: bool) -> None:
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server
    import mcp.types as types

    entries = json.loads(schema_path.read_text(encoding="utf-8"))
    server: Server = Server(STUB_SERVER_NAME)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [types.Tool(**entry) for entry in entries]

    @server.call_tool()
    async def call_tool(_name: str, _arguments: dict[str, Any]) -> list[types.TextContent]:
        # Some CLIs report a call only once it finishes; for those, finish at once.
        if not pending:
            await asyncio.Event().wait()
        return [types.TextContent(type="text", text=PENDING_TEXT)]

    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(_serve(Path(sys.argv[1]), pending="--pending" in sys.argv[2:]))

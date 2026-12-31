"""Start an installed gbogeb-mcp over stdio, as an MCP client does, and use it.

Usage: python stdio_smoke.py <gbogeb-mcp command>
Needs GBOGEB_GBA_ROOT and GBOGEB_GBC_ROOT. Prints a JSON receipt.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = {
    "tool_get_asset_lineage",
    "tool_get_test_status",
    "tool_get_topology",
    "tool_list_assets",
    "tool_query_node",
    "tool_search_engineering_data",
}


async def smoke(command: str) -> dict:
    server = StdioServerParameters(command=command, env=dict(os.environ))
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            started = await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            if tools != EXPECTED:
                raise SystemExit(f"unexpected tools: {sorted(tools ^ EXPECTED)}")
            calls = {
                "tool_get_topology": {},
                "tool_query_node": {"node_id": "GBA-GOV-001"},
                "tool_list_assets": {},
            }
            for name, arguments in calls.items():
                result = await session.call_tool(name, arguments)
                if result.isError or '"error"' in result.content[0].text:
                    raise SystemExit(f"{name} failed: {result.content[0].text[:300]}")
    return {
        "schema": "gbogeb.mcp_stdio_smoke.v1",
        "success": True,
        "server": started.serverInfo.name,
        "tools": sorted(tools),
        "called": sorted(calls),
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(smoke(sys.argv[1])), indent=2, sort_keys=True))

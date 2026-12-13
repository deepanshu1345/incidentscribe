"""Exercise the actual MCP stdio protocol, not only the Python tool functions."""

import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module", "expected"),
    [
        ("incidentscribe.mcp_servers.logs_server", {"search_logs", "error_summary"}),
        ("incidentscribe.mcp_servers.git_server", {"recent_commits", "show_diff"}),
    ],
)
async def test_server_exposes_tools_over_stdio(module, expected):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", module], cwd=str(ROOT), env=os.environ.copy()
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        response = await session.list_tools()
        assert {tool.name for tool in response.tools} == expected

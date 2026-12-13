"""Tiny MCP servers that misbehave on purpose, for the reliability tests.

Run as `python -m tests.agent.servers <mode>`: a real subprocess speaking real
stdio MCP, because a mocked session would not prove that a hanging tool can be
cut off and the client still works afterwards.
"""

from __future__ import annotations

import sys
import time


def _server(mode: str):
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError:  # MCP SDK 1.x
        from mcp.server.fastmcp import FastMCP as MCPServer

    mcp = MCPServer(f"flaky-{mode}")
    state = {"calls": 0}

    def slow_tool(service: str = "payments") -> dict:
        """Sleeps far past any timeout the client will allow."""
        time.sleep(30)
        return {"never": "returned"}

    def flaky_tool(service: str = "payments") -> dict:
        """Fails twice, then succeeds. Proves the retry actually retries."""
        state["calls"] += 1
        if state["calls"] < 3:
            raise RuntimeError(f"transient failure {state['calls']}")
        return {"ok": True, "calls": state["calls"]}

    def exploding_tool(service: str = "payments") -> dict:
        raise ValueError("unknown service")

    def chatty_tool(service: str = "payments") -> dict:
        """Returns far more than a prompt should ever see."""
        return {
            "lines": [{"message": "x" * 5000, "n": i} for i in range(500)],
            "note": "y" * 9000,
        }

    for tool in (slow_tool, flaky_tool, exploding_tool, chatty_tool):
        mcp.tool()(tool)
    return mcp


if __name__ == "__main__":
    _server(sys.argv[1] if len(sys.argv) > 1 else "default").run(transport="stdio")

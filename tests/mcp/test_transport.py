"""Exercise the actual MCP stdio protocol, not only the Python tool functions."""

import json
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


@pytest.mark.asyncio
async def test_logs_tool_returns_real_evidence_over_stdio(tmp_path):
    from datetime import UTC, datetime

    log_dir = tmp_path / "payments"
    log_dir.mkdir()
    timestamp = datetime.now(UTC).isoformat()
    (log_dir / "app.log").write_text(
        f"{timestamp} ERROR [payments] database timeout request_id=1000\n", encoding="utf-8"
    )
    env = os.environ.copy()
    env["LOGS_ROOT"] = str(tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "incidentscribe.mcp_servers.logs_server"],
        cwd=str(ROOT),
        env=env,
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        result = await session.call_tool(
            "search_logs", {"service": "payments", "query": "database"}
        )
        assert not result.is_error
        assert json.loads(result.content[0].text)["lines"][0]["message"] == (
            "database timeout request_id=1000"
        )


@pytest.mark.asyncio
async def test_git_tool_returns_real_commit_over_stdio(tmp_path):
    import subprocess

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    git("config", "user.name", "Synthetic Author")
    git("config", "user.email", "synthetic@example.invalid")
    (tmp_path / "payments").mkdir()
    (tmp_path / "payments" / "config.txt").write_text("pool_size=2\n", encoding="utf-8")
    git("add", "payments/config.txt")
    git("commit", "-qm", "Reduce pool size")
    sha = git("rev-parse", "HEAD")
    env = os.environ.copy()
    env["REPO_ROOT"] = str(tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "incidentscribe.mcp_servers.git_server"],
        cwd=str(ROOT),
        env=env,
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        result = await session.call_tool("recent_commits", {"service_path": "payments"})
        assert not result.is_error
        commits = json.loads(result.content[0].text)["commits"]
        assert commits[0]["sha"] == sha[:7]
        diff = await session.call_tool("show_diff", {"sha": sha[:7]})
        assert not diff.is_error
        assert "+pool_size=2" in json.loads(diff.content[0].text)["diff"]

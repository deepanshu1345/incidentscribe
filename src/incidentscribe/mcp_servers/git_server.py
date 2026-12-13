"""Read a bounded git history and expose it as MCP tools over stdio."""

import re
import subprocess
from datetime import UTC, datetime, timedelta


def _git(*args: str) -> str:
    from incidentscribe.config import settings

    result = subprocess.run(
        ["git", "-C", str(settings.repo_path), *args], capture_output=True, text=True, timeout=10
    )
    if result.returncode:
        raise ValueError("git operation failed: " + result.stderr.strip()[:500])
    return result.stdout


def recent_commits(service_path: str, since_hours: int = 24) -> dict:
    if since_hours < 0 or not re.fullmatch(r"[A-Za-z0-9_-]+", service_path):
        raise ValueError("invalid service or time window")
    from incidentscribe.config import settings

    path = settings.repo_path / service_path
    if not path.is_dir():
        raise ValueError("unknown service")
    cutoff = (datetime.now(UTC) - timedelta(hours=since_hours)).isoformat()
    shas = _git("log", "--format=%H", f"--since={cutoff}", "--", service_path).splitlines()
    commits = []
    for sha in shas[:100]:
        fields = _git("show", "-s", "--format=%h%x00%an%x00%s%x00%cI", sha).strip().split("\0")
        files = _git(
            "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", sha, "--", service_path
        ).splitlines()
        commits.append(
            {
                "sha": fields[0][:2000],
                "author": fields[1][:2000],
                "message": fields[2][:2000],
                "committed_at": fields[3],
                "files": [f[:2000] for f in files],
            }
        )
    return {"commits": commits}


def show_diff(sha: str, max_lines: int = 200) -> dict:
    if not re.fullmatch(r"[a-fA-F0-9]{7,40}", sha) or not 1 <= max_lines <= 200:
        raise ValueError("invalid commit SHA or line limit")
    output = _git("show", "--format=", "--no-ext-diff", "--no-color", sha)
    lines = output.splitlines()
    diff = "\n".join(lines[:max_lines])
    truncated = len(lines) > max_lines or len(diff) > 2000
    return {"sha": sha, "diff": diff[:2000], "truncated": truncated, "line_count": len(lines)}


def main():
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError:  # MCP SDK 1.x
        from mcp.server.fastmcp import FastMCP as MCPServer

    mcp = MCPServer("git")
    mcp.tool()(recent_commits)
    mcp.tool()(show_diff)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

"""Check the production client against both real stdio evidence servers."""

import subprocess
from datetime import UTC, datetime

import pytest

from incidentscribe.tools.client import ServerSpec, ToolClient


@pytest.mark.asyncio
async def test_client_collects_log_and_git_evidence(tmp_path):
    logs = tmp_path / "logs"
    service_logs = logs / "payments"
    service_logs.mkdir(parents=True)
    timestamp = datetime.now(UTC).isoformat()
    (service_logs / "app.log").write_text(
        f"{timestamp} ERROR [payments] database pool exhausted\n", encoding="utf-8"
    )
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    git("config", "user.name", "Test Author")
    git("config", "user.email", "test@example.invalid")
    (repo / "payments").mkdir()
    (repo / "payments" / "settings.txt").write_text("db_pool_size=2\n", encoding="utf-8")
    git("add", "payments/settings.txt")
    git("commit", "-qm", "Reduce pool size")
    sha = git("rev-parse", "HEAD")[:7]
    servers = (
        ServerSpec(
            "logs",
            "incidentscribe.mcp_servers.logs_server",
            ("error_summary",),
            env={"LOGS_ROOT": str(logs)},
        ),
        ServerSpec(
            "git",
            "incidentscribe.mcp_servers.git_server",
            ("recent_commits", "show_diff"),
            env={"REPO_ROOT": str(repo)},
        ),
    )
    async with ToolClient(servers, timeout=10) as client:
        errors = await client.call("error_summary", {"service": "payments"})
        commits = await client.call("recent_commits", {"service_path": "payments"})
        diff = await client.call("show_diff", {"sha": sha})
    assert errors.ok and errors.data["total"] == 1
    assert commits.ok and commits.data["commits"][0]["sha"] == sha
    assert diff.ok and "+db_pool_size=2" in diff.data["diff"]

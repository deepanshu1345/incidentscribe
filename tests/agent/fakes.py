"""A tool client that answers from a script instead of a subprocess.

It codes to contract C-1, so the graph tests do not need the real servers, a
database, or a network. `calls` records what the graph actually asked for,
which is how the step budget is asserted.
"""

from __future__ import annotations

import json
from typing import Any

from incidentscribe.db.models import ToolCallStatus
from incidentscribe.tools.base import ToolResult

REAL_ERROR = "db pool exhausted: timeout after 5000ms (conn_id=8f2a1c)"

DEFAULT_RESPONSES: dict[str, dict[str, Any]] = {
    "error_summary": {
        "errors": [
            {
                "message": REAL_ERROR,
                "count": 42,
                "first_seen": "2026-12-13T09:41:02Z",
                "last_seen": "2026-12-13T09:46:11Z",
            }
        ],
        "total": 42,
    },
    "recent_commits": {
        "commits": [
            {
                "sha": "48f759f",
                "author": "a.dev",
                "message": "reduce pool size to 2",
                "committed_at": "2026-12-13T08:10:00Z",
                "files": ["payments/db.py"],
            }
        ]
    },
    "search_logs": {
        "lines": [{"ts": "2026-12-13T09:41:02Z", "level": "ERROR", "message": REAL_ERROR}],
        "truncated": False,
        "scanned": 120,
    },
    "show_diff": {
        "sha": "48f759f",
        "diff": "-pool_size=10\n+pool_size=2",
        "truncated": False,
        "line_count": 2,
    },
}


class FakeToolClient:
    """Mimics ToolClient.call without starting anything."""

    def __init__(
        self,
        responses: dict[str, dict[str, Any]] | None = None,
        *,
        failing: set[str] | None = None,
    ) -> None:
        self._responses = {**DEFAULT_RESPONSES, **(responses or {})}
        self._failing = failing or set()
        self.calls: list[tuple[str, dict[str, Any]]] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def tools_called(self) -> list[str]:
        return [tool for tool, _ in self.calls]

    async def call(
        self, tool: str, args: dict[str, Any], *, incident_id: int | None = None
    ) -> ToolResult:
        self.calls.append((tool, args))

        if tool in self._failing:
            return ToolResult(
                tool=tool,
                ok=False,
                status=ToolCallStatus.timeout,
                error="timed out after 10s",
                attempts=3,
            )

        return ToolResult(tool=tool, ok=True, data=self._responses.get(tool, {}), duration_ms=5)


def draft_json(
    *,
    cause: str = "the connection pool was reduced to 2",
    quote: str = REAL_ERROR,
    kind: str = "log",
    ref: str = "2026-12-13T09:41:02Z",
    confidence: float = 0.8,
) -> str:
    """A valid IncidentDraft as the model would return it."""
    return json.dumps(
        {
            "summary": "payments is returning errors after a pool size change",
            "impact": "checkout failing for a share of users",
            "timeline": [{"at": "2026-12-13T09:41:02Z", "what": "errors began"}],
            "likely_causes": [
                {
                    "cause": cause,
                    "evidence": [{"kind": kind, "ref": ref, "quote": quote}],
                    "confidence": confidence,
                }
            ],
            "next_steps": ["raise the pool size back to 10", "watch error rate"],
        }
    )


def plan_json(*requests: dict[str, Any], done: bool = False) -> str:
    return json.dumps({"done": done, "requests": list(requests)})

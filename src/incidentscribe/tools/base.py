"""Types the agent sees when it calls a tool.

The agent never handles an MCP exception. A tool call either produces data or a
`ToolResult` that says it failed and why, so one dead tool degrades the draft
instead of ending the incident. That rule is what the reliability tests pin.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from incidentscribe.db.models import ToolCallStatus


class ToolCallFailed(Exception):
    """One attempt failed. Raised inside the retry loop, never to the caller."""

    def __init__(self, message: str, status: ToolCallStatus = ToolCallStatus.error) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ToolResult:
    """What one tool call produced, successful or not."""

    tool: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    status: ToolCallStatus = ToolCallStatus.ok
    duration_ms: int = 0
    attempts: int = 1
    truncated: bool = False

    @property
    def failed(self) -> bool:
        return not self.ok

    def summary(self) -> str:
        """One line for a prompt or a log."""
        if self.ok:
            return f"{self.tool}: ok in {self.duration_ms}ms"
        return f"{self.tool}: {self.status.value} after {self.attempts} attempts ({self.error})"


class ToolCallRecorder(Protocol):
    """Where an attempt gets written down. The client does not know about the DB."""

    async def record(
        self,
        *,
        incident_id: int | None,
        tool: str,
        args: dict[str, Any],
        duration_ms: int,
        status: ToolCallStatus,
        attempt: int,
        error: str | None,
    ) -> None: ...


class NullRecorder:
    """Records nothing. The default, so the client works without a database."""

    async def record(self, **_: Any) -> None:
        return None

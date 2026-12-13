"""Write every tool attempt to `tool_calls`.

Each attempt gets its own session and commits on its own. That is deliberate:
the audit row has to survive whatever happens to the work that produced it, so
a timeout followed by a rollback still leaves evidence of what was tried. An
incident you cannot explain afterwards is the thing this table exists to
prevent.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from incidentscribe.db.models import ToolCall, ToolCallStatus

log = logging.getLogger(__name__)


class DbToolCallRecorder:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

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
    ) -> None:
        if incident_id is None:
            return

        try:
            async with self._sessionmaker() as session:
                session.add(
                    ToolCall(
                        incident_id=incident_id,
                        tool=tool,
                        args=args,
                        duration_ms=duration_ms,
                        status=status,
                        attempt=attempt,
                        error=error,
                    )
                )
                await session.commit()
        except Exception:  # pragma: no cover - observability must not break the agent
            log.exception("could not record tool call %s for incident %s", tool, incident_id)


class ListRecorder:
    """Keeps attempts in memory. Used by the tests to assert on retry behaviour."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def record(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)

    def attempts_for(self, tool: str) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["tool"] == tool]

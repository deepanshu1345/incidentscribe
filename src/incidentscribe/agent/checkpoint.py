"""Where a paused incident is kept.

An incident waiting for approval may wait for hours, across a deploy. The
graph's state therefore lives in Postgres, not in the process, and
`human_review` resumes from the row rather than from memory.

The serializer needs an allowlist. LangGraph will refuse to deserialize
unregistered types in a future version, and this project puts its own dataclass
and Pydantic models into the state, so they are declared here rather than left
to a deprecation warning that becomes an outage.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from incidentscribe.config import settings

log = logging.getLogger(__name__)

# Every own type that can end up inside AgentState.
ALLOWED_MODULES = (
    ("incidentscribe.tools.base", "ToolResult"),
    ("incidentscribe.db.models", "ToolCallStatus"),
    ("incidentscribe.db.models", "IncidentStatus"),
    ("incidentscribe.agent.state", "IncidentDraft"),
    ("incidentscribe.agent.state", "InvestigationPlan"),
    ("incidentscribe.agent.state", "LikelyCause"),
    ("incidentscribe.agent.state", "Evidence"),
    ("incidentscribe.agent.state", "TimelineEntry"),
    ("incidentscribe.agent.state", "ToolRequest"),
)


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_MODULES)


def memory_checkpointer() -> InMemorySaver:
    """For tests and for a single run that does not need to survive anything."""
    return InMemorySaver(serde=serializer())


@asynccontextmanager
async def postgres_checkpointer(dsn: str | None = None) -> AsyncIterator[object]:
    """Open the Postgres checkpointer, creating its tables on first use.

    Yields an InMemorySaver instead if the database cannot be reached, so a
    developer without Docker still gets a working agent -- with a warning, and
    without persistence.
    """
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    # The checkpointer speaks psycopg, not asyncpg.
    url = dsn or settings.database_url.replace("postgresql+asyncpg://", "postgresql://")

    try:
        async with AsyncPostgresSaver.from_conn_string(url, serde=serializer()) as saver:
            await saver.setup()
            yield saver
            return
    except Exception as exc:  # pragma: no cover - environment dependent
        log.warning(
            "no Postgres checkpointer at %s (%s); falling back to memory. "
            "A paused incident will not survive a restart.",
            url,
            exc,
        )

    yield memory_checkpointer()

"""The one agent the app runs with.

The tool servers are stdio subprocesses and the checkpointer holds a connection
pool, so both are opened once at startup and shared, not created per request.
Opening them per request would spawn two Python interpreters on every approval.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from incidentscribe.agent.checkpoint import postgres_checkpointer
from incidentscribe.agent.runner import IncidentAgent
from incidentscribe.db.session import get_sessionmaker
from incidentscribe.llm import build_client
from incidentscribe.tools.client import ToolClient
from incidentscribe.tools.recorder import DbToolCallRecorder

log = logging.getLogger(__name__)


async def open_agent(stack: AsyncExitStack) -> IncidentAgent | None:
    """Start the tool servers and the checkpointer. None if that is impossible."""
    try:
        sessionmaker = get_sessionmaker()
        tools = await stack.enter_async_context(
            ToolClient(recorder=DbToolCallRecorder(sessionmaker))
        )
        checkpointer = await stack.enter_async_context(postgres_checkpointer())
        return IncidentAgent(
            llm=build_client(),
            tools=tools,
            checkpointer=checkpointer,
            sessionmaker=sessionmaker,
        )
    except Exception:
        # The API still serves alerts and incidents without an agent, which is
        # better than failing to boot. The agent routes say so with a 503.
        log.exception("could not start the agent; agent routes will return 503")
        return None


async def agent_or_503(request: Request) -> AsyncIterator[IncidentAgent]:
    agent = getattr(request.app.state, "agent", None)
    if agent is None:
        raise HTTPException(
            status_code=503,
            detail="the agent is not available; check the tool servers and the database",
        )
    yield agent


Agent = Annotated[IncidentAgent, Depends(agent_or_503)]

"""FastAPI application."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from incidentscribe.api import (
    routes_alerts,
    routes_incidents,
    routes_review,
    routes_ui,
)
from incidentscribe.api.agent_dep import open_agent
from incidentscribe.db.session import dispose_engine

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the tool servers and the checkpointer once, for the whole process."""
    async with AsyncExitStack() as stack:
        app.state.agent = await open_agent(stack)
        try:
            yield
        finally:
            app.state.agent = None
            await dispose_engine()


app = FastAPI(
    title="IncidentScribe",
    summary="Groups alert storms, gathers evidence over MCP, drafts a report a human approves.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(routes_alerts.router)
app.include_router(routes_incidents.router)
app.include_router(routes_review.router)
app.include_router(routes_ui.router)


@app.get("/healthz", tags=["meta"])
async def healthz() -> dict[str, str]:
    return {"status": "ok"}

"""Alert storm in, approved report out, over HTTP.

The agent is real: the real graph, the real grounding check, the real Postgres
checkpointer. Only the model and the tool servers are scripted, so the test
costs nothing and still exercises every decision the system makes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from incidentscribe.agent.checkpoint import serializer
from incidentscribe.agent.runner import IncidentAgent
from incidentscribe.api.agent_dep import agent_or_503
from incidentscribe.api.main import app
from incidentscribe.db.models import Incident, IncidentStatus
from incidentscribe.db.session import get_session
from incidentscribe.llm import FakeLLM
from tests.agent.fakes import FakeToolClient, draft_json, plan_json
from tests.conftest import database_url_for_tests


def am_alert(summary: str = "db pool exhausted: timeout after 5000ms") -> dict:
    return {
        "status": "firing",
        "labels": {"alertname": "DBPoolExhausted", "service": "payments", "severity": "critical"},
        "annotations": {"summary": summary},
        "startsAt": datetime.now(UTC).isoformat(),
    }


def _psycopg_dsn() -> str:
    parts = urlsplit(database_url_for_tests().replace("postgresql+asyncpg://", "postgresql://"))
    return urlunsplit(parts)


@pytest_asyncio.fixture
async def harness(db_session):
    """An app whose agent is real except for the model and the tool servers."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)
    llm = FakeLLM([plan_json(done=True), draft_json()], repeat_last=False)

    async with AsyncPostgresSaver.from_conn_string(_psycopg_dsn(), serde=serializer()) as saver:
        await saver.setup()
        agent = IncidentAgent(
            llm=llm, tools=FakeToolClient(), checkpointer=saver, sessionmaker=sessionmaker
        )

        app.dependency_overrides[get_session] = lambda: db_session
        app.dependency_overrides[agent_or_503] = lambda: agent
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, llm, sessionmaker
        app.dependency_overrides.clear()


async def _an_incident(client) -> int:
    body = (await client.post("/alerts", json={"alerts": [am_alert()] * 12})).json()
    return body["incidents"][0]["id"]


async def test_the_whole_path_from_alert_storm_to_approved_report(harness):
    client, _, sessionmaker = harness
    incident_id = await _an_incident(client)

    drafted = (await client.post(f"/incidents/{incident_id}/draft")).json()
    assert drafted["awaiting_approval"] is True
    assert drafted["status"] == "awaiting_approval"
    assert drafted["draft"]["likely_causes"][0]["cause"]
    assert drafted["dropped_causes"] == []

    # Nothing is filed until a human says so.
    assert (await client.get(f"/incidents/{incident_id}/report")).status_code == 409

    approved = (await client.post(f"/incidents/{incident_id}/approve")).json()
    assert approved["status"] == "approved"
    assert approved["awaiting_approval"] is False

    report = (await client.get(f"/incidents/{incident_id}/report")).json()
    assert report["status"] == "approved"
    assert report["approved_by"] == "reviewer"

    async with sessionmaker() as session:
        incident = await session.get(Incident, incident_id)
        assert incident.status is IncidentStatus.approved
        assert "# Incident report" in incident.final_report
        assert "## Likely causes" in incident.final_report
        assert incident.approved_at is not None


async def test_rejecting_with_a_note_produces_a_second_draft(harness):
    client, llm, _ = harness
    llm._responses.append(draft_json(cause="the pool size change at 08:10 shrank the pool"))
    incident_id = await _an_incident(client)
    await client.post(f"/incidents/{incident_id}/draft")

    rejected = (
        await client.post(
            f"/incidents/{incident_id}/reject", json={"note": "name the commit that did it"}
        )
    ).json()

    assert rejected["awaiting_approval"] is True, "the rewrite comes back for review"
    assert "08:10" in rejected["draft"]["likely_causes"][0]["cause"]
    assert "name the commit that did it" in llm.last_prompt()


async def test_you_cannot_approve_something_that_was_never_drafted(harness):
    client, _, _ = harness
    incident_id = await _an_incident(client)

    response = await client.post(f"/incidents/{incident_id}/approve")

    assert response.status_code == 409
    assert "not awaiting_approval" in response.json()["detail"]


async def test_approving_twice_is_refused(harness):
    client, _, _ = harness
    incident_id = await _an_incident(client)
    await client.post(f"/incidents/{incident_id}/draft")
    await client.post(f"/incidents/{incident_id}/approve")

    assert (await client.post(f"/incidents/{incident_id}/approve")).status_code == 409


@pytest.mark.parametrize("path", ["draft", "approve", "reject"])
async def test_an_unknown_incident_is_a_404(harness, path):
    client, _, _ = harness

    response = await client.post(f"/incidents/987654/{path}", json={"note": "x"})

    assert response.status_code == 404


async def test_the_agent_routes_say_so_when_the_agent_is_down(db_session):
    """No agent must mean 503, not a crash or a silent success."""
    app.dependency_overrides[get_session] = lambda: db_session
    app.state.agent = None
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        body = (await client.post("/alerts", json={"alerts": [am_alert()]})).json()
        incident_id = body["incidents"][0]["id"]
        response = await client.post(f"/incidents/{incident_id}/draft")
    app.dependency_overrides.clear()

    assert response.status_code == 503
    assert "agent is not available" in response.json()["detail"]

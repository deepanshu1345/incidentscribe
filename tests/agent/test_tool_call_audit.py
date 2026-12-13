"""The audit trail lands in Postgres, including for attempts that failed."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from incidentscribe.db.models import Incident, IncidentStatus, ToolCall, ToolCallStatus
from incidentscribe.tools import DbToolCallRecorder, ToolClient
from tests.agent.test_tool_client import FLAKY

NOW = datetime(2026, 12, 13, 9, 41, tzinfo=UTC)


async def _an_incident(db_session) -> int:
    incident = Incident(
        service="payments",
        fingerprint="f" * 64,
        status=IncidentStatus.drafting,
        first_seen=NOW,
        last_seen=NOW,
        alert_count=1,
    )
    db_session.add(incident)
    await db_session.commit()
    return incident.id


async def test_every_attempt_of_a_failing_tool_is_written_to_the_table(db_session):
    incident_id = await _an_incident(db_session)
    recorder = DbToolCallRecorder(async_sessionmaker(db_session.bind, expire_on_commit=False))

    async with ToolClient((FLAKY,), recorder=recorder, timeout=0.3, max_attempts=3) as tools:
        result = await tools.call("slow_tool", {"service": "payments"}, incident_id=incident_id)

    assert result.failed

    rows = (
        await db_session.scalars(
            select(ToolCall).where(ToolCall.incident_id == incident_id).order_by(ToolCall.attempt)
        )
    ).all()
    assert [row.attempt for row in rows] == [1, 2, 3]
    assert {row.status for row in rows} == {ToolCallStatus.timeout}
    assert all(row.tool == "slow_tool" for row in rows)
    assert all(row.args == {"service": "payments"} for row in rows)
    assert all("timed out" in (row.error or "") for row in rows)


async def test_a_successful_call_is_written_with_its_duration(db_session):
    incident_id = await _an_incident(db_session)
    recorder = DbToolCallRecorder(async_sessionmaker(db_session.bind, expire_on_commit=False))

    async with ToolClient((FLAKY,), recorder=recorder, timeout=10) as tools:
        result = await tools.call("chatty_tool", {}, incident_id=incident_id)

    assert result.ok
    (row,) = (
        await db_session.scalars(select(ToolCall).where(ToolCall.incident_id == incident_id))
    ).all()
    assert row.status is ToolCallStatus.ok
    assert row.attempt == 1
    assert row.error is None
    assert row.duration_ms >= 0


async def test_a_recorder_failure_never_breaks_the_tool_call(db_session):
    """Observability is not allowed to take the agent down with it."""

    class BrokenSessionmaker:
        def __call__(self):
            raise RuntimeError("database is gone")

    recorder = DbToolCallRecorder(BrokenSessionmaker())

    async with ToolClient((FLAKY,), recorder=recorder, timeout=10) as tools:
        result = await tools.call("chatty_tool", {}, incident_id=1)

    assert result.ok, "a dead audit log must not fail the call it was recording"

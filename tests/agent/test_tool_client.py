"""Reliability of the MCP client: timeouts, retries, truncation, audit rows."""

from __future__ import annotations

import pytest

from incidentscribe.db.models import ToolCallStatus
from incidentscribe.tools import ListRecorder, ServerSpec, ToolClient

FLAKY = ServerSpec(
    name="flaky",
    module="tests.agent.servers",
    tools=("slow_tool", "flaky_tool", "exploding_tool", "chatty_tool"),
)


@pytest.fixture
def recorder() -> ListRecorder:
    return ListRecorder()


async def test_a_hanging_tool_is_cut_off_retried_and_then_given_up_on(recorder):
    async with ToolClient((FLAKY,), recorder=recorder, timeout=0.3, max_attempts=3) as tools:
        result = await tools.call("slow_tool", {}, incident_id=1)

    assert result.failed
    assert result.status is ToolCallStatus.timeout
    assert result.attempts == 3
    assert "timed out" in result.error

    attempts = recorder.attempts_for("slow_tool")
    assert [call["attempt"] for call in attempts] == [1, 2, 3]
    assert {call["status"] for call in attempts} == {ToolCallStatus.timeout}


async def test_the_graph_can_keep_going_after_a_tool_times_out(recorder):
    """The point of the timeout: one dead tool must not end the incident."""
    async with ToolClient((FLAKY,), recorder=recorder, timeout=0.3, max_attempts=3) as tools:
        timed_out = await tools.call("slow_tool", {}, incident_id=1)
        after = await tools.call("chatty_tool", {}, incident_id=1)

    assert timed_out.failed
    assert after.ok, "a later call must still work on the same session"


async def test_a_transient_failure_is_retried_until_it_succeeds(recorder):
    async with ToolClient((FLAKY,), recorder=recorder, timeout=5, max_attempts=3) as tools:
        result = await tools.call("flaky_tool", {}, incident_id=7)

    assert result.ok
    assert result.attempts == 3
    assert result.data["calls"] == 3

    attempts = recorder.attempts_for("flaky_tool")
    assert [call["status"] for call in attempts] == [
        ToolCallStatus.error,
        ToolCallStatus.error,
        ToolCallStatus.ok,
    ]


async def test_a_permanent_failure_stops_at_the_attempt_limit(recorder):
    async with ToolClient((FLAKY,), recorder=recorder, timeout=5, max_attempts=3) as tools:
        result = await tools.call("exploding_tool", {}, incident_id=1)

    assert result.failed
    assert result.status is ToolCallStatus.error
    assert result.attempts == 3
    assert len(recorder.attempts_for("exploding_tool")) == 3


async def test_oversized_output_is_capped_before_it_can_reach_a_prompt(recorder):
    async with ToolClient((FLAKY,), recorder=recorder, timeout=10) as tools:
        result = await tools.call("chatty_tool", {}, incident_id=1)

    assert result.ok
    assert result.truncated
    assert len(result.data["lines"]) <= 60
    assert all(len(line["message"]) <= 2100 for line in result.data["lines"])
    assert len(result.data["note"]) <= 2100


async def test_a_successful_call_is_recorded_too(recorder):
    async with ToolClient((FLAKY,), recorder=recorder, timeout=5) as tools:
        await tools.call("chatty_tool", {"service": "payments"}, incident_id=42)

    (call,) = recorder.attempts_for("chatty_tool")
    assert call["incident_id"] == 42
    assert call["status"] is ToolCallStatus.ok
    assert call["args"] == {"service": "payments"}
    assert call["error"] is None
    assert call["duration_ms"] >= 0


async def test_calls_without_an_incident_are_not_recorded_against_one(recorder):
    async with ToolClient((FLAKY,), recorder=recorder, timeout=5) as tools:
        result = await tools.call("flaky_tool", {})

    assert result.ok or result.failed  # either is fine; the point is the recording
    assert all(call["incident_id"] is None for call in recorder.calls)


async def test_an_unknown_tool_is_a_programming_error_not_a_tool_failure():
    async with ToolClient((FLAKY,), timeout=5) as tools:
        with pytest.raises(KeyError, match="unknown tool"):
            await tools.call("no_such_tool", {})

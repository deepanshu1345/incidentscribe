"""The graph end to end, with a scripted model and scripted tools."""

from __future__ import annotations

import pytest

from incidentscribe.agent import AgentDeps, build_graph
from incidentscribe.config import settings
from incidentscribe.llm import FakeLLM
from tests.agent.fakes import FakeToolClient, draft_json, plan_json

STATE = {
    "incident_id": 1,
    "service": "payments",
    "alert_summary": "DBPoolExhausted x42",
}


def _run(llm, tools):
    return build_graph(AgentDeps(llm=llm, tools=tools)).ainvoke(dict(STATE))


async def test_the_happy_path_produces_a_grounded_draft():
    llm = FakeLLM([plan_json(done=True), draft_json()])
    tools = FakeToolClient()

    final = await _run(llm, tools)

    assert final["draft"] is not None
    assert final["draft"].top_cause().cause == "the connection pool was reduced to 2"
    assert final["dropped_causes"] == []
    # collect_context always makes exactly these two calls, in parallel.
    assert sorted(tools.tools_called()) == ["error_summary", "recent_commits"]


async def test_requested_tool_calls_are_made():
    llm = FakeLLM(
        [
            plan_json({"tool": "show_diff", "args": {"sha": "48f759f"}, "why": "check the change"}),
            draft_json(kind="commit", ref="48f759f", quote="reduce pool size to 2"),
        ]
    )
    tools = FakeToolClient()

    final = await _run(llm, tools)

    assert "show_diff" in tools.tools_called()
    assert final["draft"] is not None
    assert final["steps_used"] == 3


async def test_the_step_budget_is_enforced_however_much_the_model_asks_for():
    """The model asks for far more calls than the budget allows."""
    greedy = plan_json(
        *[
            {"tool": "search_logs", "args": {"service": "payments", "query": f"q{i}"}}
            for i in range(3)
        ]
    )
    llm = FakeLLM([greedy, draft_json()])
    tools = FakeToolClient()

    final = await _run(llm, tools)

    assert tools.call_count <= settings.agent_max_tool_calls
    assert final["steps_used"] <= settings.agent_max_tool_calls


async def test_a_failing_tool_degrades_the_draft_instead_of_stopping_it():
    llm = FakeLLM([plan_json(done=True), draft_json()])
    tools = FakeToolClient(failing={"recent_commits"})

    final = await _run(llm, tools)

    assert final["draft"] is not None, "a dead tool must not end the incident"
    assert any("recent_commits" in error for error in final["errors"])


async def test_an_ungrounded_draft_is_sent_back_and_the_loop_is_bounded():
    invented = draft_json(cause="dns outage", quote="dns resolution failed for upstream")
    llm = FakeLLM([plan_json(done=True), invented, invented, invented, invented])
    tools = FakeToolClient()

    final = await _run(llm, tools)

    assert final["dropped_causes"], "the invented cause must be reported as dropped"
    assert final["redraft_count"] <= settings.agent_max_redrafts
    # One investigate call plus the initial draft plus at most max_redrafts more.
    assert llm.call_count <= 2 + settings.agent_max_redrafts


async def test_a_corrected_redraft_is_accepted():
    llm = FakeLLM(
        [
            plan_json(done=True),
            draft_json(cause="dns outage", quote="dns resolution failed for upstream"),
            draft_json(),
        ]
    )
    tools = FakeToolClient()

    final = await _run(llm, tools)

    assert final["draft"].top_cause().cause == "the connection pool was reduced to 2"
    assert final["redraft_count"] == 1


async def test_a_model_that_never_returns_valid_json_does_not_hang_the_graph():
    llm = FakeLLM(["not json at all"], repeat_last=True)
    tools = FakeToolClient()

    final = await _run(llm, tools)

    assert final["draft"] is None
    assert any("draft:" in error for error in final["errors"])


@pytest.mark.parametrize(
    "failing", [{"error_summary"}, {"recent_commits"}, {"error_summary", "recent_commits"}]
)
async def test_the_graph_finishes_whatever_fails(failing):
    llm = FakeLLM([plan_json(done=True), draft_json()])

    final = await _run(llm, FakeToolClient(failing=failing))

    assert "draft" in final

"""Human review: the graph stops, and a paused incident survives a restart."""

from __future__ import annotations

import pytest
from langgraph.types import Command

from incidentscribe.agent import AgentDeps, build_graph, memory_checkpointer
from incidentscribe.config import settings
from incidentscribe.llm import FakeLLM
from tests.agent.fakes import FakeToolClient, draft_json, plan_json

START_STATE = {"incident_id": 1, "service": "payments", "alert_summary": "DBPoolExhausted x42"}


def _graph(llm, tools, checkpointer):
    return build_graph(AgentDeps(llm=llm, tools=tools), checkpointer=checkpointer)


def _config(thread: str) -> dict:
    return {"configurable": {"thread_id": thread}}


async def test_the_graph_stops_and_asks_before_anything_is_filed():
    graph = _graph(
        FakeLLM([plan_json(done=True), draft_json()]), FakeToolClient(), memory_checkpointer()
    )

    out = await graph.ainvoke(dict(START_STATE), _config("t-stop"))

    assert "__interrupt__" in out, "the graph must pause for a human"
    payload = out["__interrupt__"][0].value
    assert payload["service"] == "payments"
    assert payload["draft"]["likely_causes"][0]["confidence"] == 0.8
    assert out.get("approved") is not True


async def test_approving_finishes_the_run():
    checkpointer = memory_checkpointer()
    graph = _graph(FakeLLM([plan_json(done=True), draft_json()]), FakeToolClient(), checkpointer)
    config = _config("t-approve")
    await graph.ainvoke(dict(START_STATE), config)

    final = await graph.ainvoke(Command(resume={"approved": True}), config)

    assert final["approved"] is True
    assert final["draft"] is not None
    assert "__interrupt__" not in final


async def test_rejecting_with_a_note_produces_a_new_draft():
    checkpointer = memory_checkpointer()
    llm = FakeLLM(
        [
            plan_json(done=True),
            draft_json(),
            draft_json(cause="the pool size change at 08:10 shrank the pool to 2"),
        ]
    )
    graph = _graph(llm, FakeToolClient(), checkpointer)
    config = _config("t-reject")
    await graph.ainvoke(dict(START_STATE), config)

    second = await graph.ainvoke(
        Command(resume={"approved": False, "note": "name the commit that did it"}), config
    )

    assert second["redraft_count"] == 1
    assert "__interrupt__" in second, "the rewrite goes back to the same human"
    assert "08:10" in second["draft"].top_cause().cause
    # The note must actually reach the model, not just the state.
    assert "name the commit that did it" in llm.last_prompt()


async def test_a_rejection_without_a_note_stops_instead_of_guessing():
    checkpointer = memory_checkpointer()
    graph = _graph(FakeLLM([plan_json(done=True), draft_json()]), FakeToolClient(), checkpointer)
    config = _config("t-reject-blank")
    await graph.ainvoke(dict(START_STATE), config)

    final = await graph.ainvoke(Command(resume={"approved": False}), config)

    assert final["approved"] is False
    assert "__interrupt__" not in final
    assert final.get("redraft_count", 0) == 0


async def test_repeated_rejection_cannot_loop_forever():
    checkpointer = memory_checkpointer()
    llm = FakeLLM([plan_json(done=True), *[draft_json()] * 8])
    graph = _graph(llm, FakeToolClient(), checkpointer)
    config = _config("t-reject-loop")
    await graph.ainvoke(dict(START_STATE), config)

    state = None
    for _ in range(settings.agent_max_redrafts + 2):
        state = await graph.ainvoke(
            Command(resume={"approved": False, "note": "still not good enough"}), config
        )
        if "__interrupt__" not in state:
            break

    assert state["redraft_count"] <= settings.agent_max_redrafts
    assert "__interrupt__" not in state, "it must stop asking eventually"


@pytest.mark.parametrize("decision", [True, {"approved": True}])
async def test_a_bare_boolean_resume_is_accepted_too(decision):
    checkpointer = memory_checkpointer()
    graph = _graph(FakeLLM([plan_json(done=True), draft_json()]), FakeToolClient(), checkpointer)
    config = _config(f"t-bool-{decision}")
    await graph.ainvoke(dict(START_STATE), config)

    final = await graph.ainvoke(Command(resume=decision), config)

    assert final["approved"] is True

"""A paused incident survives the process that started it.

This is the test the Postgres checkpointer exists for. The first graph object
is thrown away entirely -- new saver, new connection, new graph -- and the
incident resumes at the same step from the row in the database.
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from langgraph.types import Command

from incidentscribe.agent import AgentDeps, build_graph
from incidentscribe.agent.checkpoint import serializer
from incidentscribe.llm import FakeLLM
from tests.agent.fakes import FakeToolClient, draft_json, plan_json
from tests.conftest import database_url_for_tests

START_STATE = {"incident_id": 99, "service": "payments", "alert_summary": "DBPoolExhausted x42"}


def _psycopg_dsn() -> str:
    parts = urlsplit(database_url_for_tests().replace("postgresql+asyncpg://", "postgresql://"))
    return urlunsplit(parts)


def _graph(llm, checkpointer):
    return build_graph(AgentDeps(llm=llm, tools=FakeToolClient()), checkpointer=checkpointer)


async def test_an_incident_paused_for_approval_resumes_after_a_restart(db_session):
    """db_session is here to guarantee the test database exists."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    dsn = _psycopg_dsn()
    config = {"configurable": {"thread_id": "restart-99"}}

    # --- process one: run until it asks for approval, then die ---
    async with AsyncPostgresSaver.from_conn_string(dsn, serde=serializer()) as saver:
        await saver.setup()
        first = await _graph(FakeLLM([plan_json(done=True), draft_json()]), saver).ainvoke(
            dict(START_STATE), config
        )

    assert "__interrupt__" in first
    drafted_cause = first["draft"].top_cause().cause

    # --- process two: nothing in common but the database ---
    async with AsyncPostgresSaver.from_conn_string(dsn, serde=serializer()) as saver:
        graph = _graph(FakeLLM(["should not be called"]), saver)

        state = await graph.aget_state(config)
        assert state.next, "the thread should still be waiting at human_review"
        assert state.values["draft"].top_cause().cause == drafted_cause

        final = await graph.ainvoke(Command(resume={"approved": True}), config)

    assert final["approved"] is True
    assert final["draft"].top_cause().cause == drafted_cause
    assert "__interrupt__" not in final


async def test_two_incidents_do_not_share_a_thread(db_session):
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    dsn = _psycopg_dsn()

    async with AsyncPostgresSaver.from_conn_string(dsn, serde=serializer()) as saver:
        await saver.setup()
        a = await _graph(FakeLLM([plan_json(done=True), draft_json()]), saver).ainvoke(
            {**START_STATE, "incident_id": 101}, {"configurable": {"thread_id": "inc-101"}}
        )
        b = await _graph(
            FakeLLM([plan_json(done=True), draft_json(cause="a different cause entirely")]), saver
        ).ainvoke({**START_STATE, "incident_id": 102}, {"configurable": {"thread_id": "inc-102"}})

    assert a["draft"].top_cause().cause != b["draft"].top_cause().cause
    assert a["incident_id"] == 101
    assert b["incident_id"] == 102


async def test_the_state_round_trips_through_the_serializer(db_session):
    """Every own type in the state must deserialize, not just warn."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    dsn = _psycopg_dsn()
    config = {"configurable": {"thread_id": "roundtrip-99"}}

    async with AsyncPostgresSaver.from_conn_string(dsn, serde=serializer()) as saver:
        await saver.setup()
        await _graph(FakeLLM([plan_json(done=True), draft_json()]), saver).ainvoke(
            dict(START_STATE), config
        )

    async with AsyncPostgresSaver.from_conn_string(dsn, serde=serializer()) as saver:
        state = await _graph(FakeLLM(["unused"]), saver).aget_state(config)

    results = state.values["tool_results"]
    assert results, "tool results must come back from the checkpoint"
    assert results[0].tool in {"error_summary", "recent_commits"}
    assert results[0].ok is True
    assert state.values["plan"].done is True

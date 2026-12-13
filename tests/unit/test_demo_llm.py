"""The offline demo model: it must read the evidence and quote it exactly."""

from __future__ import annotations

import json

from incidentscribe.agent.prompts import SYSTEM, draft_prompt, investigate_prompt
from incidentscribe.agent.state import IncidentDraft
from incidentscribe.llm.base import Message
from incidentscribe.llm.demo import DemoLLM, _evidence_from, _service_from
from incidentscribe.tools.base import ToolResult

ERROR_LINE = "db pool exhausted: timeout after 5000ms (conn_id=8f2a1c)"

EVIDENCE = [
    ToolResult(
        tool="error_summary",
        ok=True,
        data={
            "errors": [{"message": ERROR_LINE, "count": 42, "first_seen": "2026-12-13T09:41:02Z"}],
            "total": 42,
        },
    ),
    ToolResult(
        tool="recent_commits",
        ok=True,
        data={
            "commits": [{"sha": "48f759f", "message": "reduce pool size to 2", "files": ["db.py"]}]
        },
    ),
    ToolResult(tool="show_diff", ok=True, data={"sha": "48f759f", "diff": "-pool=10\n+pool=2"}),
]


def _full_prompt(results=EVIDENCE, service="payments") -> str:
    return SYSTEM + "\n" + draft_prompt(service, "DBPoolExhausted x42", results)


def test_every_tool_block_is_found_not_just_the_first():
    """Regression: the old regex saw only the first block, so commits vanished."""
    found = _evidence_from(_full_prompt())

    assert sorted(found) == ["error_summary", "recent_commits", "show_diff"]
    assert found["recent_commits"]["commits"][0]["sha"] == "48f759f"


def test_the_service_is_not_scraped_out_of_the_system_prompt():
    """Regression: 'an incident report for a human' made every service 'a'."""
    assert _service_from(_full_prompt()) == "payments"
    assert _service_from(SYSTEM + "\n" + investigate_prompt("search", "x", EVIDENCE, 4)) == "search"


async def test_the_draft_it_writes_is_valid_and_quotes_the_evidence():
    draft_text = (await DemoLLM().complete([Message(role="user", content=_full_prompt())])).text
    draft = IncidentDraft.model_validate_json(draft_text)

    assert "payments" in draft.summary
    cause = draft.top_cause()
    assert "48f759f" in cause.cause
    quotes = {evidence.quote for evidence in cause.evidence}
    assert ERROR_LINE in quotes
    assert "reduce pool size to 2" in quotes


async def test_its_draft_passes_the_grounding_check():
    """The point of the demo model: a draft a human can actually be shown."""
    from incidentscribe.agent.grounding import validate_draft

    text = (await DemoLLM().complete([Message(role="user", content=_full_prompt())])).text
    report = validate_draft(IncidentDraft.model_validate_json(text), EVIDENCE)

    assert report.dropped == []
    assert report.grounded_share == 1.0


async def test_with_no_evidence_it_says_so_instead_of_inventing_a_cause():
    failed = [ToolResult(tool="error_summary", ok=False, error="timed out")]
    text = (await DemoLLM().complete([Message(role="user", content=_full_prompt(failed))])).text
    draft = IncidentDraft.model_validate_json(text)

    assert "unclear" in draft.top_cause().cause
    assert draft.top_cause().evidence == []
    assert draft.top_cause().confidence <= 0.2


async def test_it_asks_for_one_diff_and_then_stops():
    llm = DemoLLM()
    first = await llm.complete(
        [Message(role="user", content=investigate_prompt("payments", "x", EVIDENCE[:2], 4))]
    )
    plan = json.loads(first.text)
    assert plan["done"] is False
    assert plan["requests"][0]["tool"] == "show_diff"

    second = await llm.complete(
        [Message(role="user", content=investigate_prompt("payments", "x", EVIDENCE, 3))]
    )
    assert json.loads(second.text)["done"] is True, "it must not keep asking for the same diff"

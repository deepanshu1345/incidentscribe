"""The graph's nodes.

Each one takes the state and returns only the keys it changed. The step budget
is enforced here rather than trusted to the model: `investigate` cannot spend
more than `AGENT_MAX_TOOL_CALLS` calls however many it asks for, and the
redraft loop is bounded by `AGENT_MAX_REDRAFTS`.
"""

from __future__ import annotations

import asyncio
import logging

from langgraph.types import interrupt

from incidentscribe.agent.grounding import validate_draft
from incidentscribe.agent.prompts import (
    SYSTEM,
    draft_prompt,
    investigate_prompt,
    redraft_prompt,
)
from incidentscribe.agent.state import (
    AgentState,
    IncidentDraft,
    InvestigationPlan,
)
from incidentscribe.config import settings
from incidentscribe.llm.base import LLMClient, LLMError, Message
from incidentscribe.llm.structured import StructuredOutputError, complete_structured
from incidentscribe.tools.base import ToolResult
from incidentscribe.tools.client import ToolClient

log = logging.getLogger(__name__)


class AgentDeps:
    """What the nodes need from the outside world, passed in rather than imported.

    Keeping the LLM and the tool client here is what lets every node be tested
    with a scripted fake and no network.
    """

    def __init__(self, llm: LLMClient, tools: ToolClient) -> None:
        self.llm = llm
        self.tools = tools


def make_nodes(deps: AgentDeps) -> dict[str, object]:
    """Build the node callables bound to these dependencies."""

    async def collect_context(state: AgentState) -> AgentState:
        """The two calls worth making every time, in parallel."""
        service = state["service"]
        incident_id = state.get("incident_id")

        results = await asyncio.gather(
            deps.tools.call(
                "error_summary", {"service": service, "since_minutes": 30}, incident_id=incident_id
            ),
            deps.tools.call(
                "recent_commits",
                {"service_path": service, "since_hours": 24},
                incident_id=incident_id,
            ),
        )

        failures = [result.summary() for result in results if result.failed]
        if failures:
            log.warning("collect_context degraded: %s", failures)

        return {
            "tool_results": list(results),
            "steps_used": state.get("steps_used", 0) + len(results),
            "errors": [*state.get("errors", []), *failures],
        }

    async def investigate(state: AgentState) -> AgentState:
        """Let the model spend what is left of the budget, and no more."""
        budget = settings.agent_max_tool_calls
        steps_used = state.get("steps_used", 0)
        steps_left = max(0, budget - steps_used)
        results = state.get("tool_results", [])

        if steps_left == 0:
            log.info("step budget exhausted before investigate; drafting with what we have")
            return {"plan": InvestigationPlan(done=True)}

        prompt = investigate_prompt(
            state["service"], state.get("alert_summary", ""), results, steps_left
        )
        try:
            plan, _ = await complete_structured(
                deps.llm,
                [Message(role="system", content=SYSTEM), Message(role="user", content=prompt)],
                InvestigationPlan,
            )
        except (StructuredOutputError, LLMError) as exc:
            # A model that cannot say what it wants does not get to stall the
            # incident. Draft from what collect_context already found.
            log.warning("investigate could not plan (%s); drafting with current evidence", exc)
            return {
                "plan": InvestigationPlan(done=True),
                "errors": [*state.get("errors", []), f"investigate: {exc}"],
            }

        if plan.done or not plan.requests:
            return {"plan": plan}

        allowed = plan.requests[:steps_left]
        if len(allowed) < len(plan.requests):
            log.info(
                "trimmed %d requested calls to %d to stay inside the budget",
                len(plan.requests),
                len(allowed),
            )

        extra: list[ToolResult] = []
        for request in allowed:
            extra.append(
                await deps.tools.call(
                    request.tool, request.args, incident_id=state.get("incident_id")
                )
            )

        return {
            "plan": plan,
            "tool_results": extra,
            "steps_used": steps_used + len(extra),
            "errors": [
                *state.get("errors", []),
                *[result.summary() for result in extra if result.failed],
            ],
        }

    async def draft(state: AgentState) -> AgentState:
        """Write the report. A failure here is reported, not hidden."""
        results = state.get("tool_results", [])
        note = state.get("reviewer_note")
        dropped = state.get("dropped_causes") or []

        messages = [
            Message(role="system", content=SYSTEM),
            Message(
                role="user",
                content=draft_prompt(
                    state["service"], state.get("alert_summary", ""), results, note
                ),
            ),
        ]
        if dropped:
            messages.append(Message(role="user", content=redraft_prompt(dropped)))

        try:
            written, _ = await complete_structured(deps.llm, messages, IncidentDraft)
        except (StructuredOutputError, LLMError) as exc:
            log.error("draft failed: %s", exc)
            return {"draft": None, "errors": [*state.get("errors", []), f"draft: {exc}"]}

        return {"draft": written}

    async def validate(state: AgentState) -> AgentState:
        """Drop any cause whose evidence is not in the tool output."""
        written = state.get("draft")
        if written is None:
            return {"dropped_causes": [], "grounded": False}

        report = validate_draft(written, state.get("tool_results", []))
        if not report.dropped:
            return {"dropped_causes": [], "grounded": True}

        log.info("grounding dropped %d cause(s): %s", len(report.dropped), report.dropped)

        if report.kept:
            # Keep the grounded causes and carry on; a partly checkable draft is
            # still worth a human's time.
            written = written.model_copy(update={"likely_causes": report.kept})
            return {"draft": written, "dropped_causes": report.dropped, "grounded": True}

        # Nothing survived. Ask for one rewrite before giving a human a draft
        # with no checkable cause in it.
        return {"dropped_causes": report.dropped, "draft": written, "grounded": False}

    async def human_review(state: AgentState) -> AgentState:
        """Stop and wait for a person. Nothing is filed before this returns.

        `interrupt()` suspends the graph and persists it. The process can die
        here and the incident resumes at this exact point, which is the whole
        reason the checkpointer is Postgres and not memory.
        """
        written = state.get("draft")
        decision = interrupt(
            {
                "incident_id": state.get("incident_id"),
                "service": state.get("service"),
                "draft": written.model_dump() if written else None,
                "dropped_causes": state.get("dropped_causes") or [],
                "errors": state.get("errors") or [],
            }
        )

        # Whatever the reviewer sent back when the graph was resumed.
        if isinstance(decision, dict):
            approved = bool(decision.get("approved"))
            note = decision.get("note")
        else:
            approved = bool(decision)
            note = None

        return {"approved": approved, "reviewer_note": note}

    return {
        "collect_context": collect_context,
        "investigate": investigate,
        "draft": draft,
        "validate": validate,
        "human_review": human_review,
    }

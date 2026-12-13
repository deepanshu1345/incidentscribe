"""The agent's state and the shape of what it produces.

Contract C-4. The draft is a validated Pydantic model rather than free text for
one reason: every claimed cause has to carry evidence that can be checked
against the tool output it supposedly came from. Prose cannot be checked.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator

from incidentscribe.tools.base import ToolResult


class Evidence(BaseModel):
    kind: Literal["log", "commit"]
    ref: str = Field(description="commit sha for a commit, log timestamp for a log line")
    quote: str = Field(description="text copied verbatim from a tool output")


class LikelyCause(BaseModel):
    cause: str
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


class TimelineEntry(BaseModel):
    at: str
    what: str


class IncidentDraft(BaseModel):
    """What a human is asked to approve."""

    summary: str = Field(max_length=400)
    impact: str
    timeline: list[TimelineEntry] = Field(default_factory=list)
    likely_causes: list[LikelyCause] = Field(min_length=1, max_length=3)
    next_steps: list[str] = Field(default_factory=list)

    @field_validator("likely_causes")
    @classmethod
    def _most_confident_first(cls, causes: list[LikelyCause]) -> list[LikelyCause]:
        return sorted(causes, key=lambda cause: cause.confidence, reverse=True)

    def top_cause(self) -> LikelyCause | None:
        return self.likely_causes[0] if self.likely_causes else None


class ToolRequest(BaseModel):
    """One tool call the model wants to make during `investigate`."""

    tool: Literal["search_logs", "error_summary", "recent_commits", "show_diff"]
    args: dict[str, Any] = Field(default_factory=dict)
    why: str = Field(default="", description="why this call is worth a step of the budget")


class InvestigationPlan(BaseModel):
    """The model's answer to "what else do you need?"."""

    done: bool = Field(default=False, description="true when the evidence is sufficient")
    requests: list[ToolRequest] = Field(default_factory=list, max_length=3)


def merge_tool_results(
    existing: list[ToolResult] | None, incoming: list[ToolResult] | None
) -> list[ToolResult]:
    """Reducer: nodes append evidence, they never replace what came before."""
    return [*(existing or []), *(incoming or [])]


class AgentState(TypedDict, total=False):
    """What flows through the graph.

    `tool_results` accumulates through a reducer because `collect_context` and
    `investigate` both add to it and LangGraph merges concurrent writes.
    """

    incident_id: int
    service: str
    alert_summary: str
    tool_results: Annotated[list[ToolResult], merge_tool_results]
    plan: InvestigationPlan | None
    draft: IncidentDraft | None
    dropped_causes: list[str]
    # Whether any cause in the current draft survived the grounding check. Kept
    # explicit: inferring it from `likely_causes` is wrong, because a rejected
    # draft still carries the causes that were rejected.
    grounded: bool
    redraft_count: int
    reviewer_note: str | None
    approved: bool
    steps_used: int
    errors: list[str]

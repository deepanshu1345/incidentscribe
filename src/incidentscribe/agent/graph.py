"""Wire the nodes into a graph.

    collect_context -> investigate -> draft -> validate -> human_review -> end
                                       ^                       |
                                       +------- reject --------+

Two loops, both counted. `validate` sends an ungrounded draft back to `draft`
while the redraft count is under `AGENT_MAX_REDRAFTS`; a reviewer who rejects
with a note does the same. There is no edge in this graph that can be taken an
unbounded number of times, which is the answer to "what stops it looping
forever?".

`human_review` suspends the graph with `interrupt()`. With a Postgres
checkpointer the suspended state outlives the process, so an incident paused
for approval survives a restart and resumes at the same step.
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.graph import END, START, StateGraph

from incidentscribe.agent.nodes import AgentDeps, make_nodes
from incidentscribe.agent.state import AgentState
from incidentscribe.config import settings

log = logging.getLogger(__name__)


def _after_validate(state: AgentState) -> Literal["count_redraft", "human_review"]:
    """Rewrite an ungrounded draft, or put it in front of a person."""
    dropped = state.get("dropped_causes") or []

    if not dropped or state.get("grounded"):
        return "human_review"

    if state.get("redraft_count", 0) >= settings.agent_max_redrafts:
        log.warning("redraft limit reached; sending an ungrounded draft to review")
        return "human_review"

    return "count_redraft"


def _after_review(state: AgentState) -> Literal["count_redraft", "__end__"]:
    """A rejection is a redraft request, and it spends from the same budget."""
    if state.get("approved"):
        return END

    if state.get("redraft_count", 0) >= settings.agent_max_redrafts:
        log.warning("redraft limit reached after rejection; stopping")
        return END

    if not state.get("reviewer_note"):
        # Rejected with no guidance: another attempt would produce the same
        # draft, so stop and let a human take it from here.
        return END

    return "count_redraft"


def _count_redraft(state: AgentState) -> AgentState:
    return {"redraft_count": state.get("redraft_count", 0) + 1}


def build_graph(deps: AgentDeps, *, checkpointer=None, with_review: bool = True):
    """Compile the graph.

    `checkpointer` is what makes a paused incident survive a restart. Without
    one the graph still runs, but an interrupt cannot be resumed, so
    `with_review=False` is there for callers that only want a draft.
    """
    nodes = make_nodes(deps)
    builder = StateGraph(AgentState)

    builder.add_node("collect_context", nodes["collect_context"])
    builder.add_node("investigate", nodes["investigate"])
    builder.add_node("draft", nodes["draft"])
    builder.add_node("validate", nodes["validate"])
    builder.add_node("count_redraft", _count_redraft)

    builder.add_edge(START, "collect_context")
    builder.add_edge("collect_context", "investigate")
    builder.add_edge("investigate", "draft")
    builder.add_edge("draft", "validate")
    builder.add_edge("count_redraft", "draft")

    if with_review:
        builder.add_node("human_review", nodes["human_review"])
        builder.add_conditional_edges("validate", _after_validate)
        builder.add_conditional_edges("human_review", _after_review)
    else:
        builder.add_conditional_edges(
            "validate",
            lambda state: END if _after_validate(state) == "human_review" else "count_redraft",
            {"count_redraft": "count_redraft", END: END},
        )

    return builder.compile(checkpointer=checkpointer)

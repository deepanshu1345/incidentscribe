"""Wire the nodes into a graph.

    collect_context -> investigate -> draft -> validate -> (redraft | end)

`validate` can send the work back to `draft`, but only while the redraft count
is under `AGENT_MAX_REDRAFTS`. Every loop in this graph has a counter behind it;
there is no edge that can be taken an unbounded number of times.

Human review is C8 and arrives as an `interrupt()` after `validate`.
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.graph import END, START, StateGraph

from incidentscribe.agent.nodes import AgentDeps, make_nodes
from incidentscribe.agent.state import AgentState
from incidentscribe.config import settings

log = logging.getLogger(__name__)


def _needs_redraft(state: AgentState) -> Literal["draft", "__end__"]:
    """Send it back only if nothing checkable survived, and only so many times."""
    dropped = state.get("dropped_causes") or []

    if not dropped:
        return END

    if state.get("grounded"):
        # At least one cause checked out; a human can work with that.
        return END

    if state.get("redraft_count", 0) >= settings.agent_max_redrafts:
        log.warning("redraft limit reached; handing over an ungrounded draft for review")
        return END

    return "draft"


def _count_redraft(state: AgentState) -> AgentState:
    return {"redraft_count": state.get("redraft_count", 0) + 1}


def build_graph(deps: AgentDeps):
    """The compiled graph, without a checkpointer. C8 adds persistence."""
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
    builder.add_conditional_edges("validate", _needs_redraft, {"draft": "count_redraft", END: END})
    builder.add_edge("count_redraft", "draft")

    return builder.compile()

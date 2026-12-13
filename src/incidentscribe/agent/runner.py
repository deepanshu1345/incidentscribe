"""Run the agent for one incident and keep the database in step with it.

The graph owns the reasoning; this module owns the incident row. It is the only
place that moves an incident between statuses, so the status in Postgres and the
state in the checkpointer cannot drift apart.

One thread id per incident: `incident-<id>`. That is what makes approve and
reject, arriving minutes later on a different request, resume the right graph.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from incidentscribe.agent.graph import build_graph
from incidentscribe.agent.nodes import AgentDeps
from incidentscribe.agent.state import IncidentDraft
from incidentscribe.db.models import Incident, IncidentStatus
from incidentscribe.llm.base import LLMClient
from incidentscribe.tools.client import ToolClient

log = logging.getLogger(__name__)


def thread_id(incident_id: int) -> str:
    return f"incident-{incident_id}"


def thread_config(incident_id: int) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id(incident_id)}}


@dataclass
class AgentOutcome:
    incident_id: int
    status: IncidentStatus
    draft: IncidentDraft | None
    dropped_causes: list[str]
    errors: list[str]
    awaiting_approval: bool


class IncidentAgent:
    """Drives the graph for one incident at a time."""

    def __init__(
        self,
        llm: LLMClient,
        tools: ToolClient,
        checkpointer: Any,
        sessionmaker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._graph = build_graph(AgentDeps(llm=llm, tools=tools), checkpointer=checkpointer)
        self._sessionmaker = sessionmaker

    async def draft_for(self, incident_id: int) -> AgentOutcome:
        """Run from the start until it asks for approval."""
        async with self._sessionmaker() as session:
            incident = await session.get(Incident, incident_id)
            if incident is None:
                raise KeyError(f"no incident {incident_id}")
            alert_summary = await self._summarise(session, incident)
            incident.status = IncidentStatus.drafting
            await session.commit()
            service = incident.service

        result = await self._graph.ainvoke(
            {
                "incident_id": incident_id,
                "service": service,
                "alert_summary": alert_summary,
                "steps_used": 0,
                "redraft_count": 0,
                "errors": [],
            },
            thread_config(incident_id),
        )
        return await self._persist(incident_id, result)

    async def submit_decision(
        self, incident_id: int, *, approved: bool, note: str | None = None
    ) -> AgentOutcome:
        """Resume a paused graph with a reviewer's answer."""
        result = await self._graph.ainvoke(
            Command(resume={"approved": approved, "note": note}),
            thread_config(incident_id),
        )
        return await self._persist(incident_id, result, decided_by="reviewer", approved=approved)

    async def _summarise(self, session: AsyncSession, incident: Incident) -> str:
        """The alerts, as a few lines the model can read."""
        await session.refresh(incident, ["alerts"])
        lines = [
            f"{incident.alert_count} alert(s) on {incident.service}, "
            f"first {incident.first_seen:%Y-%m-%dT%H:%M:%SZ}, "
            f"last {incident.last_seen:%Y-%m-%dT%H:%M:%SZ}"
        ]
        seen: set[str] = set()
        for alert in incident.alerts:
            key = f"{alert.alertname}: {alert.normalised_message}"
            if key not in seen:
                seen.add(key)
                lines.append(f"- [{alert.severity}] {alert.alertname}: {alert.message}")
        return "\n".join(lines[:12])

    async def _persist(
        self,
        incident_id: int,
        result: dict[str, Any],
        *,
        decided_by: str | None = None,
        approved: bool | None = None,
    ) -> AgentOutcome:
        awaiting = "__interrupt__" in result
        draft: IncidentDraft | None = result.get("draft")
        dropped = result.get("dropped_causes") or []
        errors = result.get("errors") or []

        if awaiting:
            status = IncidentStatus.awaiting_approval
        elif result.get("approved"):
            status = IncidentStatus.approved
        elif approved is False:
            status = IncidentStatus.rejected
        else:
            # The graph finished without asking and without approval: the draft
            # failed. Leave it open rather than pretending it was reviewed.
            status = IncidentStatus.open

        async with self._sessionmaker() as session:
            incident = await session.get(Incident, incident_id)
            if incident is None:  # pragma: no cover - deleted mid-run
                raise KeyError(f"no incident {incident_id}")

            incident.status = status
            incident.draft = draft.model_dump(mode="json") if draft else None
            incident.redraft_count = result.get("redraft_count", 0)
            incident.reviewer_note = result.get("reviewer_note")

            if status is IncidentStatus.approved:
                incident.final_report = _as_markdown(draft) if draft else None
                incident.approved_by = decided_by or "reviewer"
                incident.approved_at = datetime.now(UTC)

            await session.commit()

        log.info("incident %s is now %s", incident_id, status.value)
        return AgentOutcome(
            incident_id=incident_id,
            status=status,
            draft=draft,
            dropped_causes=dropped,
            errors=errors,
            awaiting_approval=awaiting,
        )


def _as_markdown(draft: IncidentDraft) -> str:
    """The approved report, as something a human would paste into a ticket."""
    out = [
        "# Incident report\n",
        f"**Summary.** {draft.summary}\n",
        f"**Impact.** {draft.impact}\n",
    ]

    if draft.timeline:
        out.append("## Timeline\n")
        out += [f"- `{entry.at}` {entry.what}" for entry in draft.timeline]
        out.append("")

    out.append("## Likely causes\n")
    for cause in draft.likely_causes:
        out.append(f"### {cause.cause} (confidence {cause.confidence:.0%})")
        for evidence in cause.evidence:
            out.append(f"- {evidence.kind} `{evidence.ref}`: {evidence.quote}")
        out.append("")

    if draft.next_steps:
        out.append("## Next steps\n")
        out += [f"- {step}" for step in draft.next_steps]

    return "\n".join(out).strip() + "\n"

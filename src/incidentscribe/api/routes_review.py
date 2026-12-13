"""Drafting an incident, and the approve / reject decision.

Nothing is filed by these routes except what a person approved: `approve` is
the only path that writes `final_report`.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from incidentscribe.api.agent_dep import Agent
from incidentscribe.api.deps import Session
from incidentscribe.api.schemas import IncidentDetail
from incidentscribe.db.models import Incident, IncidentStatus

router = APIRouter(prefix="/incidents", tags=["review"])


class RejectRequest(BaseModel):
    note: str = Field(default="", max_length=2000)


class DecisionResponse(BaseModel):
    incident_id: int
    status: str
    awaiting_approval: bool
    dropped_causes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    draft: dict | None = None


def _response(outcome) -> DecisionResponse:
    return DecisionResponse(
        incident_id=outcome.incident_id,
        status=outcome.status.value,
        awaiting_approval=outcome.awaiting_approval,
        dropped_causes=outcome.dropped_causes,
        errors=outcome.errors,
        draft=outcome.draft.model_dump(mode="json") if outcome.draft else None,
    )


async def _must_exist(session: Session, incident_id: int) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return incident


@router.post("/{incident_id}/draft", response_model=DecisionResponse)
async def draft_incident(incident_id: int, agent: Agent, session: Session) -> DecisionResponse:
    """Run the agent until it asks for approval."""
    await _must_exist(session, incident_id)
    return _response(await agent.draft_for(incident_id))


@router.post("/{incident_id}/approve", response_model=DecisionResponse)
async def approve(incident_id: int, agent: Agent, session: Session) -> DecisionResponse:
    incident = await _must_exist(session, incident_id)
    if incident.status is not IncidentStatus.awaiting_approval:
        raise HTTPException(
            status_code=409,
            detail=f"incident is {incident.status.value}, not awaiting_approval",
        )
    return _response(await agent.submit_decision(incident_id, approved=True))


@router.post("/{incident_id}/reject", response_model=DecisionResponse)
async def reject(
    incident_id: int, body: RejectRequest, agent: Agent, session: Session
) -> DecisionResponse:
    incident = await _must_exist(session, incident_id)
    if incident.status is not IncidentStatus.awaiting_approval:
        raise HTTPException(
            status_code=409,
            detail=f"incident is {incident.status.value}, not awaiting_approval",
        )
    return _response(
        await agent.submit_decision(incident_id, approved=False, note=body.note or None)
    )


@router.get("/{incident_id}/report", response_model=IncidentDetail)
async def report(incident_id: int, session: Session) -> Incident:
    """The approved report. 409 until a human has approved it."""
    incident = await _must_exist(session, incident_id)
    if incident.status is not IncidentStatus.approved:
        raise HTTPException(
            status_code=409, detail="no approved report; a human has not approved this incident"
        )
    return incident

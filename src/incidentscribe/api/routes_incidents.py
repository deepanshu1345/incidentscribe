"""Reading incidents. The approve/reject routes arrive with task C9."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from incidentscribe.api.deps import Session
from incidentscribe.api.schemas import IncidentDetail, IncidentSummary
from incidentscribe.db.models import Incident, IncidentStatus

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=list[IncidentSummary])
async def list_incidents(
    session: Session,
    status: IncidentStatus | None = None,
    service: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Incident]:
    stmt = select(Incident).order_by(Incident.last_seen.desc()).limit(limit)
    if status is not None:
        stmt = stmt.where(Incident.status == status)
    if service is not None:
        stmt = stmt.where(Incident.service == service)
    return list(await session.scalars(stmt))


@router.get("/{incident_id}", response_model=IncidentDetail)
async def get_incident(
    incident_id: int,
    session: Session,
) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return incident

"""POST /alerts: take an Alertmanager webhook and group it."""

from __future__ import annotations

import logging

from fastapi import APIRouter

from incidentscribe.api.deps import Session
from incidentscribe.api.schemas import (
    AlertmanagerWebhook,
    IncidentRef,
    IngestResponse,
)
from incidentscribe.grouping import IncomingAlert, ingest_alert

log = logging.getLogger(__name__)
router = APIRouter(tags=["alerts"])


@router.post("/alerts", response_model=IngestResponse)
async def receive_alerts(
    payload: AlertmanagerWebhook,
    session: Session,
) -> IngestResponse:
    """Accept a batch of alerts and return the incidents they landed on.

    Resolved alerts are counted and dropped: v1 only reasons about firing ones.
    The whole batch commits once, so a storm cannot leave half-grouped rows.
    """
    refs: list[IncidentRef] = []
    skipped = 0

    for alert in payload.alerts:
        if alert.status != "firing":
            skipped += 1
            continue

        result = await ingest_alert(
            session,
            IncomingAlert(
                service=alert.service,
                alertname=alert.alertname,
                message=alert.message,
                severity=alert.severity,
                starts_at=alert.starts_at,
                labels=alert.labels,
            ),
        )
        refs.append(
            IncidentRef(
                id=result.incident_id,
                service=result.service,
                created=result.created,
                reason=result.reason,
            )
        )

    await session.commit()
    log.info("ingested %d alerts into %d incident refs", len(refs), len({r.id for r in refs}))
    return IngestResponse(incidents=refs, accepted=len(refs), skipped=skipped)

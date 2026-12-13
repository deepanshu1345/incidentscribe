"""Attach an incoming alert to an open incident, or start a new one.

Rule (spec 7.1): an alert joins an open incident for the same service when the
fingerprint matches, or when that incident saw any alert inside the grouping
window. The window is what makes a storm of slightly different messages collapse
instead of opening twenty incidents a minute apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from incidentscribe.config import settings
from incidentscribe.db.models import Alert, Incident, IncidentStatus
from incidentscribe.grouping.fingerprint import fingerprint
from incidentscribe.grouping.normalise import normalise_message
from incidentscribe.grouping.similarity import is_related

OPEN_STATUSES = (
    IncidentStatus.open,
    IncidentStatus.drafting,
    IncidentStatus.awaiting_approval,
)


@dataclass(frozen=True)
class IncomingAlert:
    service: str
    alertname: str
    message: str
    severity: str = "warning"
    starts_at: datetime | None = None
    labels: dict | None = None

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.service, self.alertname, self.message)


@dataclass(frozen=True)
class GroupingResult:
    incident_id: int
    service: str
    created: bool
    reason: str  # "new" | "same_fingerprint" | "within_window"


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def find_matching_incident(
    session: AsyncSession, incoming: IncomingAlert, now: datetime
) -> tuple[Incident | None, str]:
    """Pick the incident this alert belongs to, and say why."""
    window_start = now - timedelta(minutes=settings.grouping_window_minutes)

    # An exact fingerprint match wins however old it is: the same alert firing
    # again is the same problem. The match is against every alert already
    # attached to the incident, not just the one that opened it -- an incident
    # collects new fingerprints as the window pulls related alerts in, and those
    # have to keep matching afterwards -- an incident is better modelled as a
    # set of fingerprints than as the single one that opened it.
    exact = (
        select(Incident)
        .join(Alert, Alert.incident_id == Incident.id)
        .where(
            Incident.service == incoming.service,
            Incident.status.in_(OPEN_STATUSES),
            Alert.fingerprint == incoming.fingerprint,
        )
        .order_by(Incident.last_seen.desc(), Incident.id.desc())
        .limit(1)
    )
    if (incident := (await session.scalars(exact)).first()) is not None:
        return incident, "same_fingerprint"

    stmt = (
        select(Incident)
        .where(
            Incident.service == incoming.service,
            Incident.status.in_(OPEN_STATUSES),
        )
        .order_by(Incident.last_seen.desc(), Incident.id.desc())
    )
    candidates = (await session.scalars(stmt)).all()

    # Otherwise fall back to the time window on the same service: most recent
    # first, so a fresh storm does not get stapled to a stale incident. Being
    # inside the window is necessary but not sufficient -- the alert also has to
    # look related to what the incident has already seen. Without that second
    # condition two unrelated failures in one service merge, which measured as
    # pairwise precision 0.442 on the 10-scenario set.
    incoming_normalised = normalise_message(incoming.message)
    for incident in candidates:
        if _utc(incident.last_seen) < window_start:
            continue

        seen = (
            await session.execute(
                select(Alert.alertname, Alert.normalised_message)
                .where(Alert.incident_id == incident.id)
                .distinct()
            )
        ).all()

        if is_related(
            incoming.alertname,
            incoming_normalised,
            [(name, message) for name, message in seen],
            min_similarity=settings.grouping_min_similarity,
        ):
            return incident, "within_window"

    return None, "new"


async def ingest_alert(
    session: AsyncSession, incoming: IncomingAlert, now: datetime | None = None
) -> GroupingResult:
    """Persist one alert and return the incident it landed on."""
    now = _utc(now)
    starts_at = _utc(incoming.starts_at)

    incident, reason = await find_matching_incident(session, incoming, now)
    created = incident is None

    if incident is None:
        incident = Incident(
            service=incoming.service,
            fingerprint=incoming.fingerprint,
            status=IncidentStatus.open,
            first_seen=starts_at,
            last_seen=starts_at,
            alert_count=0,
        )
        session.add(incident)
        await session.flush()

    alert = Alert(
        fingerprint=incoming.fingerprint,
        service=incoming.service,
        alertname=incoming.alertname,
        severity=incoming.severity,
        message=incoming.message,
        normalised_message=normalise_message(incoming.message),
        labels=incoming.labels or {},
        starts_at=starts_at,
        incident_id=incident.id,
    )
    session.add(alert)

    incident.alert_count += 1
    if starts_at < _utc(incident.first_seen):
        incident.first_seen = starts_at
    if starts_at > _utc(incident.last_seen):
        incident.last_seen = starts_at

    await session.flush()
    return GroupingResult(
        incident_id=incident.id,
        service=incident.service,
        created=created,
        reason=reason,
    )

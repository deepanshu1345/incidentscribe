"""Grouping behaviour against a real database.

The cases worth keeping are the ones that are easy to forget: the exact window
boundary, and an alert that arrives before the incident it might join.
"""

from datetime import UTC, datetime, timedelta

import pytest

from incidentscribe.config import settings
from incidentscribe.db.models import Incident, IncidentStatus
from incidentscribe.grouping import IncomingAlert, ingest_alert

NOW = datetime(2026, 12, 13, 9, 41, tzinfo=UTC)
WINDOW = timedelta(minutes=settings.grouping_window_minutes)


def alert(message: str, *, service: str = "payments", name: str = "DBPoolExhausted", at=NOW):
    return IncomingAlert(
        service=service, alertname=name, message=message, severity="critical", starts_at=at
    )


async def test_first_alert_opens_an_incident(db_session):
    result = await ingest_alert(db_session, alert("db pool exhausted after 5000ms"), now=NOW)

    assert result.created is True
    assert result.reason == "new"
    incident = await db_session.get(Incident, result.incident_id)
    assert incident.status is IncidentStatus.open
    assert incident.alert_count == 1


async def test_a_storm_of_near_duplicates_becomes_one_incident(db_session):
    messages = [f"db pool exhausted: timeout after {5000 + i}ms (conn={i:06x})" for i in range(25)]
    results = [
        await ingest_alert(db_session, alert(m, at=NOW + timedelta(seconds=i)), now=NOW)
        for i, m in enumerate(messages)
    ]

    assert len({r.incident_id for r in results}) == 1
    assert sum(r.created for r in results) == 1
    incident = await db_session.get(Incident, results[0].incident_id)
    assert incident.alert_count == 25


async def test_a_different_service_gets_its_own_incident(db_session):
    first = await ingest_alert(db_session, alert("pool exhausted"), now=NOW)
    second = await ingest_alert(db_session, alert("pool exhausted", service="search"), now=NOW)

    assert first.incident_id != second.incident_id
    assert second.created is True


async def test_same_fingerprint_rejoins_however_old_the_incident_is(db_session):
    # Exact match must beat recency, even hours later.
    first = await ingest_alert(db_session, alert("pool exhausted"), now=NOW)
    later = NOW + timedelta(hours=4)
    second = await ingest_alert(db_session, alert("pool exhausted", at=later), now=later)

    assert second.incident_id == first.incident_id
    assert second.reason == "same_fingerprint"


async def test_a_fingerprint_the_window_pulled_in_keeps_matching(db_session):
    """An incident collects fingerprints. All of them stay matchable."""
    first = await ingest_alert(db_session, alert("pool exhausted"), now=NOW)
    inside = NOW + timedelta(minutes=2)
    second = await ingest_alert(db_session, alert("queue backed up", at=inside), now=inside)
    assert second.incident_id == first.incident_id
    assert second.reason == "within_window"

    # Long after the window, the second message fires again. It belongs to the
    # same incident because that incident has already seen this fingerprint.
    much_later = NOW + timedelta(hours=3)
    third = await ingest_alert(db_session, alert("queue backed up", at=much_later), now=much_later)
    assert third.incident_id == first.incident_id
    assert third.reason == "same_fingerprint"


@pytest.mark.parametrize(
    ("gap", "expected_reason"),
    [(WINDOW - timedelta(seconds=1), "within_window"), (WINDOW + timedelta(seconds=1), "new")],
)
async def test_the_window_edge(db_session, gap, expected_reason):
    # The boundary is the whole point of the rule, so pin both sides.
    await ingest_alert(db_session, alert("pool exhausted"), now=NOW)
    later = NOW + gap
    result = await ingest_alert(db_session, alert("disk nearly full", at=later), now=later)

    assert result.reason == expected_reason


async def test_a_closed_incident_is_not_reopened(db_session):
    first = await ingest_alert(db_session, alert("pool exhausted"), now=NOW)
    incident = await db_session.get(Incident, first.incident_id)
    incident.status = IncidentStatus.approved
    await db_session.flush()

    second = await ingest_alert(db_session, alert("pool exhausted"), now=NOW)

    assert second.incident_id != first.incident_id
    assert second.created is True


async def test_first_and_last_seen_track_the_storm(db_session):
    early, late = NOW - timedelta(minutes=3), NOW + timedelta(minutes=3)
    result = await ingest_alert(db_session, alert("pool exhausted", at=NOW), now=NOW)
    await ingest_alert(db_session, alert("pool exhausted", at=late), now=late)
    await ingest_alert(db_session, alert("pool exhausted", at=early), now=late)

    incident = await db_session.get(Incident, result.incident_id)
    assert incident.first_seen == early
    assert incident.last_seen == late
    assert incident.alert_count == 3


async def test_the_raw_message_is_kept_next_to_the_normalised_one(db_session):
    raw = "DB pool exhausted: timeout after 5000ms (conn_id=8f2a1c)"
    result = await ingest_alert(db_session, alert(raw), now=NOW)

    incident = await db_session.get(Incident, result.incident_id)
    await db_session.refresh(incident, ["alerts"])
    saved = incident.alerts[0]
    assert saved.message == raw
    assert saved.normalised_message == "db pool exhausted: timeout after <n>ms (conn_id=<id>)"


async def test_an_unrelated_failure_in_the_same_service_gets_its_own_incident(db_session):
    """The window alone used to merge these two. Measured cost: precision 0.442."""
    first = await ingest_alert(
        db_session, alert("db pool exhausted: timeout after 5000ms"), now=NOW
    )

    two_minutes_later = NOW + timedelta(minutes=2)
    second = await ingest_alert(
        db_session,
        alert(
            "payment gateway url invalid, got 404",
            name="GatewayUnreachable",
            at=two_minutes_later,
        ),
        now=two_minutes_later,
    )

    assert second.incident_id != first.incident_id
    assert second.reason == "new"


async def test_a_reworded_alert_in_the_window_still_joins(db_session):
    first = await ingest_alert(
        db_session, alert("db pool exhausted: timeout after 5000ms"), now=NOW
    )

    later = NOW + timedelta(minutes=2)
    second = await ingest_alert(
        db_session,
        alert("db pool exhausted, timeout reached after 6200ms", name="DBPoolSlow", at=later),
        now=later,
    )

    assert second.incident_id == first.incident_id
    assert second.reason == "within_window"


async def test_the_same_rule_firing_again_joins_even_with_a_new_message(db_session):
    first = await ingest_alert(db_session, alert("db pool exhausted after 5000ms"), now=NOW)

    later = NOW + timedelta(minutes=2)
    second = await ingest_alert(
        db_session, alert("connections queueing, none free", at=later), now=later
    )

    assert second.incident_id == first.incident_id
    assert second.reason == "within_window"

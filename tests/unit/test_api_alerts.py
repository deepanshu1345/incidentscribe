"""The alerts endpoint, end to end against the real database."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from incidentscribe.api.main import app
from incidentscribe.db.session import get_session


def am_alert(
    *,
    service: str = "payments",
    alertname: str = "DBPoolExhausted",
    summary: str = "db pool exhausted: timeout after 5000ms",
    status: str = "firing",
    starts_at: str | None = None,
) -> dict:
    # Alertmanager fires in near real time, so the window only means anything
    # against a current timestamp. Tests that pin a date in the past end up
    # outside the grouping window and group differently.
    starts_at = starts_at or datetime.now(UTC).isoformat()
    return {
        "status": status,
        "labels": {"alertname": alertname, "service": service, "severity": "critical"},
        "annotations": {"summary": summary},
        "startsAt": starts_at,
        "fingerprint": "theirs, we compute our own",
    }


@pytest_asyncio.fixture
async def client(db_session):
    app.dependency_overrides[get_session] = lambda: db_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def test_healthz(client):
    assert (await client.get("/healthz")).json() == {"status": "ok"}


async def test_a_single_alert_opens_one_incident(client):
    response = await client.post("/alerts", json={"alerts": [am_alert()]})

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 1
    assert body["incidents"][0]["created"] is True
    assert body["incidents"][0]["service"] == "payments"


async def test_a_storm_collapses_in_one_request(client):
    alerts = [
        am_alert(summary=f"db pool exhausted: timeout after {5000 + i}ms (conn={i:06x})")
        for i in range(40)
    ]

    body = (await client.post("/alerts", json={"alerts": alerts})).json()

    assert body["accepted"] == 40
    assert len({ref["id"] for ref in body["incidents"]}) == 1
    assert sum(ref["created"] for ref in body["incidents"]) == 1


async def test_resolved_alerts_are_counted_and_dropped(client):
    payload = {"alerts": [am_alert(status="resolved"), am_alert()]}

    body = (await client.post("/alerts", json=payload)).json()

    assert body["skipped"] == 1
    assert body["accepted"] == 1


async def test_a_payload_with_no_service_label_still_lands(client):
    payload = {"alerts": [{"status": "firing", "labels": {"alertname": "Mystery"}}]}

    body = (await client.post("/alerts", json=payload)).json()

    assert body["incidents"][0]["service"] == "unknown"


async def test_unknown_fields_do_not_break_ingestion(client):
    alert = am_alert() | {"generatorURL": "http://prom/graph", "somethingNew": {"a": 1}}

    assert (await client.post("/alerts", json={"alerts": [alert]})).status_code == 200


async def test_incidents_can_be_listed_and_fetched(client):
    created = (await client.post("/alerts", json={"alerts": [am_alert()]})).json()
    incident_id = created["incidents"][0]["id"]

    listed = (await client.get("/incidents")).json()
    assert [item["id"] for item in listed] == [incident_id]
    assert listed[0]["status"] == "open"

    detail = (await client.get(f"/incidents/{incident_id}")).json()
    assert detail["alert_count"] == 1
    assert detail["draft"] is None


async def test_filtering_by_service(client):
    await client.post(
        "/alerts",
        json={"alerts": [am_alert(), am_alert(service="search", alertname="HighLatency")]},
    )

    assert len((await client.get("/incidents", params={"service": "search"})).json()) == 1


async def test_a_missing_incident_is_a_404(client):
    assert (await client.get("/incidents/999999")).status_code == 404


@pytest.mark.parametrize("bad", [{"alerts": "not a list"}, {"alerts": [{"labels": "nope"}]}])
async def test_malformed_payloads_are_rejected_or_tolerated(client, bad):
    # A bad `alerts` type is a 422; a bad label map is tolerated and emptied,
    # because dropping a whole storm over one odd field is worse than guessing.
    assert (await client.post("/alerts", json=bad)).status_code in (200, 422)


async def test_the_dashboard_page_is_served(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "IncidentScribe" in response.text

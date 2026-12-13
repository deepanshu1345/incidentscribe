"""Request and response shapes. Contract C-3 in collab/CONTRACTS.md."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AlertmanagerAlert(BaseModel):
    """One alert out of an Alertmanager v4 webhook.

    Alertmanager sends more than this. We read what we need and keep the whole
    label set, so nothing is lost and we are not coupled to their payload.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    status: str = "firing"
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    starts_at: datetime | None = Field(default=None, alias="startsAt")
    ends_at: datetime | None = Field(default=None, alias="endsAt")

    @field_validator("labels", "annotations", mode="before")
    @classmethod
    def _stringify(cls, value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {str(k): str(v) for k, v in value.items()}

    @property
    def service(self) -> str:
        return self.labels.get("service") or self.labels.get("job") or "unknown"

    @property
    def alertname(self) -> str:
        return self.labels.get("alertname") or "UnnamedAlert"

    @property
    def severity(self) -> str:
        return self.labels.get("severity") or "warning"

    @property
    def message(self) -> str:
        """Alertmanager has no single message field; pick the best one we got."""
        for key in ("summary", "description", "message"):
            if value := self.annotations.get(key):
                return value
        return self.alertname


class AlertmanagerWebhook(BaseModel):
    model_config = ConfigDict(extra="allow")

    alerts: list[AlertmanagerAlert] = Field(default_factory=list)


class IncidentRef(BaseModel):
    id: int
    service: str
    created: bool
    reason: str


class IngestResponse(BaseModel):
    incidents: list[IncidentRef]
    accepted: int
    skipped: int = 0


class IncidentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    service: str
    status: str
    alert_count: int
    first_seen: datetime
    last_seen: datetime

    @field_validator("status", mode="before")
    @classmethod
    def _enum_value(cls, value: object) -> str:
        return getattr(value, "value", value)


class IncidentDetail(IncidentSummary):
    draft: dict | None = None
    final_report: str | None = None
    reviewer_note: str | None = None
    approved_by: str | None = None

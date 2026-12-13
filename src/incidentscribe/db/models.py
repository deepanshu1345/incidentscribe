"""Tables: alerts, incidents, tool_calls. Spec section 6."""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class IncidentStatus(enum.StrEnum):
    open = "open"
    drafting = "drafting"
    awaiting_approval = "awaiting_approval"
    approved = "approved"
    rejected = "rejected"


class ToolCallStatus(enum.StrEnum):
    ok = "ok"
    timeout = "timeout"
    error = "error"


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service: Mapped[str] = mapped_column(String(100), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[IncidentStatus] = mapped_column(
        Enum(IncidentStatus, name="incident_status"),
        default=IncidentStatus.open,
        server_default=IncidentStatus.open.value,
        index=True,
    )
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    alert_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    draft: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    final_report: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    redraft_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    alerts: Mapped[list[Alert]] = relationship(back_populates="incident")
    tool_calls: Mapped[list[ToolCall]] = relationship(back_populates="incident")

    __table_args__ = (
        # The grouping lookup: open incident, same service, same fingerprint.
        Index("ix_incidents_group_lookup", "service", "fingerprint", "status"),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    service: Mapped[str] = mapped_column(String(100), index=True)
    alertname: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(32), default="warning", server_default="warning")
    message: Mapped[str] = mapped_column(Text)
    normalised_message: Mapped[str] = mapped_column(Text)
    labels: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    incident_id: Mapped[int | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    incident: Mapped[Incident | None] = relationship(back_populates="alerts")


class ToolCall(Base):
    """Every MCP and LLM call, so a bad draft can be explained after the fact."""

    __tablename__ = "tool_calls"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    tool: Mapped[str] = mapped_column(String(100))
    args: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[ToolCallStatus] = mapped_column(Enum(ToolCallStatus, name="tool_call_status"))
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    incident: Mapped[Incident] = relationship(back_populates="tool_calls")

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class AgentRunQuotaReservation(Base):
    """Idempotent quota reservation for one P3 agent run."""

    __tablename__ = "agent_run_quota_reservations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    usage_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    units: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="reserved"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "agent_run_id"],
            ["agent_runs.institution_id", "agent_runs.id"],
            name="fk_agent_run_quota_run_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "usage_id"],
            ["workload_quota_usage.institution_id", "workload_quota_usage.id"],
            name="fk_agent_run_quota_usage_scope",
        ),
        UniqueConstraint("agent_run_id", name="uq_agent_run_quota_reservation_run"),
        CheckConstraint("units > 0", name="ck_agent_run_quota_units"),
        CheckConstraint(
            "status IN ('reserved', 'consumed', 'released')",
            name="ck_agent_run_quota_status",
        ),
    )

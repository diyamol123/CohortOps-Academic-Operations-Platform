"""Durable, scoped outbox for deferred P3 trigger events."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, Integer, String, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class P3TriggerOutbox(Base):
    """One durable trigger candidate per immutable source event or Signal."""

    __tablename__ = "p3_trigger_outbox"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    program_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("case_events.id", name="fk_p3_outbox_source_event"),
        nullable=True,
    )
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    source_signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    trigger_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    capability: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="deferred")
    defer_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            ["support_cases.institution_id", "support_cases.program_id", "support_cases.id"],
            name="fk_p3_outbox_case_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_p3_outbox_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "source_signal_id"],
            ["signals.institution_id", "signals.program_id", "signals.id"],
            name="fk_p3_outbox_source_signal_scope",
        ),
        UniqueConstraint("source_event_id", "capability", name="uq_p3_outbox_event_capability"),
        UniqueConstraint("source_signal_id", "capability", name="uq_p3_outbox_signal_capability"),
        CheckConstraint("trigger_revision > 0", name="ck_p3_outbox_trigger_revision"),
        CheckConstraint(
            """
            (
                capability = 'learner_case_preparation'
                AND case_id IS NOT NULL AND source_event_id IS NOT NULL
                AND cohort_id IS NULL AND source_signal_id IS NULL
            )
            OR
            (
                capability = 'cohort_investigation'
                AND cohort_id IS NOT NULL AND source_signal_id IS NOT NULL
                AND case_id IS NULL AND source_event_id IS NULL
            )
            """,
            name="ck_p3_outbox_trigger_subject",
        ),
        CheckConstraint(
            "capability IN ('learner_case_preparation', 'cohort_investigation')",
            name="ck_p3_outbox_capability",
        ),
        CheckConstraint(
            "status IN ('pending', 'deferred', 'processed', 'failed')",
            name="ck_p3_outbox_status",
        ),
        Index(
            "ix_p3_outbox_dispatch",
            "institution_id", "program_id", "status", "created_at",
        ),
    )

"""Institution-scoped support cases, immutable case events, and follow-ups."""

import uuid

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class SupportCase(Base):
    """Current state of a learner support case."""

    __tablename__ = "support_cases"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    enrollment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    concern: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="new"
    )
    team_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    assignee_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    disposition: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_support_case_enrollment_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_support_case_team_scope",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_support_case_scope_id",
        ),
        CheckConstraint(
            "status IN ('new', 'assigned', 'in_progress', "
            "'awaiting_follow_up', 'resolved')",
            name="ck_support_case_status",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_support_case_revision_positive",
        ),
        Index(
            "uq_active_support_case_enrollment_concern",
            "institution_id",
            "program_id",
            "enrollment_id",
            "concern",
            unique=True,
            postgresql_where=text("status <> 'resolved'"),
        ),
    )


class CaseEvent(Base):
    """Append-only history of case actions and state transitions."""

    __tablename__ = "case_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    from_status: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    to_status: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    event_data: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_case_event_case_scope",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "case_id", "revision",
            name="uq_case_event_revision",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_case_event_revision_positive",
        ),
        Index(
            "ix_case_events_case_time",
            "institution_id", "case_id", "occurred_at",
        ),
    )


class FollowUp(Base):
    """Independently tracked follow-up work associated with a case."""

    __tablename__ = "follow_ups"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="open"
    )
    owner_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_follow_up_case_scope",
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'completed', 'cancelled')",
            name="ck_follow_up_status",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_follow_up_revision_positive",
        ),
        Index(
            "ix_follow_ups_case_due",
            "institution_id", "case_id", "due_at",
        ),
    )

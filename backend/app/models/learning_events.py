"""Institution-scoped connectors and revision-preserving learning events."""

from decimal import Decimal

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class Connector(Base):
    __tablename__ = "connectors"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    connector_key: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    name: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="active"
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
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
            ["institution_id"],
            ["institutions.id"],
            name="fk_connector_institution",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_connector_program_institution",
        ),
        UniqueConstraint(
            "institution_id", "id",
            name="uq_connector_institution_id",
        ),
        UniqueConstraint(
            "institution_id", "connector_key",
            name="uq_connector_institution_key",
        ),
        CheckConstraint("revision > 0", name="ck_connector_revision_positive"),
    )


class LearningEvent(Base):
    """Stable identity for one event from an external source."""

    __tablename__ = "learning_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    enrollment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    external_event_id: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    latest_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "connector_id"],
            ["connectors.institution_id", "connectors.id"],
            name="fk_learning_event_connector_institution",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_learning_event_enrollment_program_institution",
        ),
        UniqueConstraint(
            "institution_id", "id",
            name="uq_learning_event_institution_id",
        ),
        UniqueConstraint(
            "institution_id", "connector_id", "external_event_id",
            name="uq_learning_event_source_key",
        ),
        CheckConstraint(
            "latest_revision IS NULL OR latest_revision >= 0",
            name="ck_learning_event_latest_revision",
        ),
    )


class LearningEventRevision(Base):
    """Immutable source-event revision history."""

    __tablename__ = "learning_event_revisions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    learning_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    provenance: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )

    attendance_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    missed_submissions: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "learning_event_id"],
            ["learning_events.institution_id", "learning_events.id"],
            name="fk_event_revision_event_institution",
        ),
        UniqueConstraint(
            "institution_id", "learning_event_id", "revision",
            name="uq_learning_event_revision",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_learning_event_revision_positive",
        ),
        CheckConstraint(
            "attendance_rate IS NULL OR (attendance_rate >= 0 AND attendance_rate <= 100)",
            name="ck_learning_event_attendance_rate_range",
        ),
        CheckConstraint(
            "missed_submissions IS NULL OR missed_submissions >= 0",
            name="ck_learning_event_missed_submissions_nonnegative",
        ),
    )

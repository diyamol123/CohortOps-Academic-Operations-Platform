"""Institution-scoped learner and cohort signals."""

import uuid

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)

from sqlalchemy.dialects.postgresql import UUID, JSONB

from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class Signal(Base):
    """A measured concern associated with one enrollment or cohort."""

    __tablename__ = "signals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )

    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )

    enrollment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    concern: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    measured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    coverage_status: Mapped[str] = mapped_column(
        String(30), nullable=False
    )

    evidence_references: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )

    policy_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    source_watermark: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_signal_enrollment_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            [
                "cohorts.institution_id",
                "cohorts.program_id",
                "cohorts.id",
            ],
            name="fk_signal_cohort_scope",
        ),
        UniqueConstraint(
            "institution_id", "id",
            name="uq_signal_institution_id",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_signal_program_scope",
        ),
        CheckConstraint(
            """
            (enrollment_id IS NOT NULL AND cohort_id IS NULL)
            OR
            (enrollment_id IS NULL AND cohort_id IS NOT NULL)
            """,
            name="ck_signal_exactly_one_target",
        ),
        CheckConstraint(
            "policy_revision > 0",
            name="ck_signal_policy_revision_positive",
        ),
        CheckConstraint(
            "coverage_status IN ('complete', 'partial', 'incomplete', 'unknown')",
            name="ck_signal_coverage_status",
        ),
    )

"""Stable findings, immutable revisions, and revision-specific membership."""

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


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_finding_program_scope",
        ),
        UniqueConstraint(
            "institution_id", "id",
            name="uq_finding_institution_id",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_finding_program_scope",
        ),
    )


class FindingRevision(Base):
    __tablename__ = "finding_revisions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    scope_type: Mapped[str] = mapped_column(String(30), nullable=False)
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    triggering_signal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    evidence_links: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "finding_id"],
            ["findings.institution_id", "findings.program_id", "findings.id"],
            name="fk_finding_revision_parent",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_finding_revision_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "triggering_signal_id"],
            ["signals.institution_id", "signals.program_id", "signals.id"],
            name="fk_finding_revision_signal_scope",
        ),
        UniqueConstraint(
            "institution_id", "finding_id", "revision",
            name="uq_finding_revision_number",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "finding_id", "revision",
            name="uq_finding_revision_program_scope",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_finding_revision_positive",
        ),
        CheckConstraint(
            "scope_type IN ('program', 'cohort')",
            name="ck_finding_revision_scope_type",
        ),
        CheckConstraint(
            "(scope_type = 'program' AND cohort_id IS NULL) OR "
            "(scope_type = 'cohort' AND cohort_id IS NOT NULL)",
            name="ck_finding_revision_scope_target",
        ),
    )


class FindingMembership(Base):
    __tablename__ = "finding_memberships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    finding_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    enrollment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            [
                "institution_id",
                "program_id",
                "finding_id",
                "finding_revision",
            ],
            [
                "finding_revisions.institution_id",
                "finding_revisions.program_id",
                "finding_revisions.finding_id",
                "finding_revisions.revision",
            ],
            name="fk_finding_membership_revision",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_finding_membership_enrollment",
        ),
        UniqueConstraint(
            "institution_id",
            "program_id",
            "finding_id",
            "finding_revision",
            "enrollment_id",
            name="uq_finding_membership_enrollment",
        ),
        CheckConstraint(
            "finding_revision > 0",
            name="ck_finding_membership_revision_positive",
        ),
    )

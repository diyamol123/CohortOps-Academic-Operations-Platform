"""Versioned proposals and immutable approval snapshots."""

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


class Proposal(Base):
    """Current version of an operational proposal."""

    __tablename__ = "proposals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="draft"
    )
    content: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    finding_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    finding_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    case_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    configuration_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(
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
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_proposal_program_scope",
        ),
        ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_proposal_creator",
        ),
        ForeignKeyConstraint(
            [
                "institution_id", "program_id",
                "finding_id", "finding_revision",
            ],
            [
                "finding_revisions.institution_id",
                "finding_revisions.program_id",
                "finding_revisions.finding_id",
                "finding_revisions.revision",
            ],
            name="fk_proposal_finding_snapshot",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_proposal_case_scope",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_proposal_program_scope_id",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_proposal_revision_positive",
        ),
        CheckConstraint(
            "configuration_revision > 0",
            name="ck_proposal_configuration_revision_positive",
        ),
        CheckConstraint(
            "finding_revision IS NULL OR finding_revision > 0",
            name="ck_proposal_finding_revision_positive",
        ),
        CheckConstraint(
            "case_revision IS NULL OR case_revision > 0",
            name="ck_proposal_case_revision_positive",
        ),
        CheckConstraint(
            "(finding_id IS NULL) = (finding_revision IS NULL)",
            name="ck_proposal_finding_snapshot_pair",
        ),
        CheckConstraint(
            "(case_id IS NULL) = (case_revision IS NULL)",
            name="ck_proposal_case_snapshot_pair",
        ),
        CheckConstraint(
            "finding_id IS NOT NULL OR case_id IS NOT NULL",
            name="ck_proposal_has_snapshot_source",
        ),
        CheckConstraint(
            "status IN ('draft', 'approved', 'rejected', "
            "'expired', 'superseded')",
            name="ck_proposal_status",
        ),
    )


class ProposalApproval(Base):
    """Immutable approval decision bound to an exact proposal revision."""

    __tablename__ = "proposal_approvals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    proposal_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    proposal_content: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False
    )
    content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    finding_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    finding_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    case_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    configuration_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    approver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "proposal_id"],
            [
                "proposals.institution_id",
                "proposals.program_id",
                "proposals.id",
            ],
            name="fk_proposal_approval_proposal_scope",
        ),
        ForeignKeyConstraint(
            ["approver_id"],
            ["user_identities.id"],
            name="fk_proposal_approval_approver",
        ),
        ForeignKeyConstraint(
            [
                "institution_id", "program_id",
                "finding_id", "finding_revision",
            ],
            [
                "finding_revisions.institution_id",
                "finding_revisions.program_id",
                "finding_revisions.finding_id",
                "finding_revisions.revision",
            ],
            name="fk_proposal_approval_finding_snapshot",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_proposal_approval_case_scope",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_proposal_approval_scope_id",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            "finding_id", "finding_revision",
            name="uq_proposal_approval_finding_snapshot",
        ),
        UniqueConstraint(
            "institution_id", "program_id",
            "proposal_id", "proposal_revision",
            name="uq_proposal_approval_revision",
        ),
        CheckConstraint(
            "proposal_revision > 0",
            name="ck_proposal_approval_revision_positive",
        ),
        CheckConstraint(
            "configuration_revision > 0",
            name="ck_proposal_approval_config_revision_positive",
        ),
        CheckConstraint(
            "(finding_id IS NULL) = (finding_revision IS NULL)",
            name="ck_proposal_approval_finding_pair",
        ),
        CheckConstraint(
            "(case_id IS NULL) = (case_revision IS NULL)",
            name="ck_proposal_approval_case_pair",
        ),
    )


class ProposalApprovalTarget(Base):
    """Exact enrollment targets selected in an approval decision."""

    __tablename__ = "proposal_approval_targets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    enrollment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    finding_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    finding_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            [
                "institution_id", "program_id", "approval_id",
                "finding_id", "finding_revision",
            ],
            [
                "proposal_approvals.institution_id",
                "proposal_approvals.program_id",
                "proposal_approvals.id",
                "proposal_approvals.finding_id",
                "proposal_approvals.finding_revision",
            ],
            name="fk_proposal_target_approval_snapshot",
        ),
        ForeignKeyConstraint(
            [
                "institution_id", "program_id", "finding_id",
                "finding_revision", "enrollment_id",
            ],
            [
                "finding_memberships.institution_id",
                "finding_memberships.program_id",
                "finding_memberships.finding_id",
                "finding_memberships.finding_revision",
                "finding_memberships.enrollment_id",
            ],
            name="fk_proposal_target_finding_membership",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "approval_id"],
            [
                "proposal_approvals.institution_id",
                "proposal_approvals.program_id",
                "proposal_approvals.id",
            ],
            name="fk_proposal_approval_target_approval",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_proposal_approval_target_enrollment",
        ),
        UniqueConstraint(
            "institution_id", "program_id",
            "approval_id", "enrollment_id",
            name="uq_proposal_approval_target_enrollment",
        ),
        CheckConstraint(
            "(finding_id IS NULL) = (finding_revision IS NULL)",
            name="ck_proposal_target_finding_snapshot_pair",
        ),
        CheckConstraint(
            "finding_revision IS NULL OR finding_revision > 0",
            name="ck_proposal_target_finding_revision_positive",
        ),
    )

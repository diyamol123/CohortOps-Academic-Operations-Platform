"""Durable P4 learner consent, bound action commands, targets, and attempt ledger."""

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
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


json_type = JSON().with_variant(JSONB(), "postgresql")


class LearnerConsent(Base):
    """Institution- and program-scoped outreach consent per enrollment/channel."""

    __tablename__ = "learner_consents"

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
    channel: Mapped[str] = mapped_column(String(40), nullable=False)
    consent_status: Mapped[str] = mapped_column(String(30), nullable=False)
    recipient_destination: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    evidence: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_learner_consent_enrollment_scope",
        ),
        ForeignKeyConstraint(
            ["updated_by"],
            ["user_identities.id"],
            name="fk_learner_consent_actor",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "enrollment_id", "channel",
            name="uq_learner_consent_enrollment_channel",
        ),
        CheckConstraint(
            "consent_status IN ('granted', 'denied', 'pending', 'revoked')",
            name="ck_learner_consent_status",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_learner_consent_revision_positive",
        ),
    )


class ActionCommand(Base):
    """Execution command bound atomically to an exact ProposalApproval snapshot."""

    __tablename__ = "action_commands"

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
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    proposal_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    command_key: Mapped[str] = mapped_column(String(200), nullable=False)
    command_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="pending"
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    outreach_config_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    outreach_config_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    outreach_content_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    playbook_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    channel: Mapped[str | None] = mapped_column(String(40), nullable=True)
    template_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "approval_id"],
            [
                "proposal_approvals.institution_id",
                "proposal_approvals.program_id",
                "proposal_approvals.id",
            ],
            name="fk_action_command_approval_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "proposal_id"],
            [
                "proposals.institution_id",
                "proposals.program_id",
                "proposals.id",
            ],
            name="fk_action_command_proposal_scope",
        ),
        ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_action_command_creator",
        ),
        UniqueConstraint(
            "institution_id", "command_key",
            name="uq_action_command_idempotency_key",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "approval_id",
            name="uq_action_command_approval",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_action_command_scope_id",
        ),
        CheckConstraint(
            "command_type IN ('bulk_assignment', 'team_escalation', "
            "'intervention_outreach', 'cohort_review')",
            name="ck_action_command_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'in_flight', 'completed', 'partial', "
            "'failed', 'unknown_reconciliation', 'cancelled')",
            name="ck_action_command_status",
        ),
        CheckConstraint(
            "proposal_revision > 0",
            name="ck_action_command_proposal_revision_positive",
        ),
    )


class ActionCommandTarget(Base):
    """Per-target durable outbox row, lease state, and reconciliation record."""

    __tablename__ = "action_command_targets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    command_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    enrollment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    expected_case_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    target_team_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    target_assignee_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    follow_up_title: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    follow_up_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    playbook_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    channel: Mapped[str | None] = mapped_column(String(40), nullable=True)
    template_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recipient_destination: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    execution_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="pending"
    )
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    leased_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    provider_idempotency_key: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    provider_correlation_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    intervention_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    safe_detail: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    executed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reconciled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    reconciled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reconciliation_note: Mapped[str | None] = mapped_column(
        String(300), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "command_id"],
            [
                "action_commands.institution_id",
                "action_commands.program_id",
                "action_commands.id",
            ],
            name="fk_command_target_command_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "approval_id", "enrollment_id"],
            [
                "proposal_approval_targets.institution_id",
                "proposal_approval_targets.program_id",
                "proposal_approval_targets.approval_id",
                "proposal_approval_targets.enrollment_id",
            ],
            name="fk_command_target_approved_target",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_command_target_case_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "target_team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_command_target_team_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "intervention_id"],
            [
                "interventions.institution_id",
                "interventions.program_id",
                "interventions.id",
            ],
            name="fk_command_target_intervention_scope",
        ),
        ForeignKeyConstraint(
            ["reconciled_by"],
            ["user_identities.id"],
            name="fk_command_target_reconciler",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "command_id", "enrollment_id",
            name="uq_command_target_enrollment",
        ),
        UniqueConstraint(
            "institution_id", "provider_idempotency_key",
            name="uq_command_target_provider_idempotency",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_command_target_scope_id",
        ),
        CheckConstraint(
            "execution_status IN ('pending', 'in_flight', 'confirmed', 'failed', "
            "'unknown_delivery', 'rejected_stale', 'rejected_consent', "
            "'rejected_scope', 'rejected_revoked', 'cancelled')",
            name="ck_command_target_execution_status",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_command_target_attempt_count_nonnegative",
        ),
        Index(
            "ix_action_command_targets_status_created",
            "institution_id", "execution_status", "created_at",
        ),
    )


class InterventionDeliveryAttempt(Base):
    """Immutable append-only audit ledger of execution & reconciliation attempts."""

    __tablename__ = "intervention_delivery_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    command_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    command_target_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    intervention_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    phase: Mapped[str] = mapped_column(String(40), nullable=False)
    worker_lease_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    provider_idempotency_key: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    provider_correlation_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    safe_detail: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "command_id"],
            [
                "action_commands.institution_id",
                "action_commands.program_id",
                "action_commands.id",
            ],
            name="fk_attempt_command_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "command_target_id"],
            [
                "action_command_targets.institution_id",
                "action_command_targets.program_id",
                "action_command_targets.id",
            ],
            name="fk_attempt_target_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "intervention_id"],
            [
                "interventions.institution_id",
                "interventions.program_id",
                "interventions.id",
            ],
            name="fk_attempt_intervention_scope",
        ),
        CheckConstraint(
            "attempt_number >= 0",
            name="ck_attempt_number_nonnegative",
        ),
        CheckConstraint(
            "phase IN ('started', 'confirmed', 'transient_failed', "
            "'permanent_failed', 'timeout_unknown', 'rejected_pre_dispatch', "
            "'reconciled', 'cancelled')",
            name="ck_attempt_phase",
        ),
        Index(
            "ix_delivery_attempts_target_recorded",
            "command_target_id", "recorded_at",
        ),
    )

"""P5 outcome windows, IdP group mappings, retention policies, and readiness records."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


json_type = JSON().with_variant(JSONB(), "postgresql")


class OutcomeWindow(Base):
    """Institution- and program-scoped observation window for outcome review."""

    __tablename__ = "outcome_windows"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    qualifying_activity_definition: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    window_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="open"
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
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
            name="fk_outcome_window_program_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_outcome_window_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_outcome_window_creator",
        ),
        ForeignKeyConstraint(
            ["closed_by"],
            ["user_identities.id"],
            name="fk_outcome_window_closer",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_outcome_window_scope_id",
        ),
        CheckConstraint(
            "window_end >= window_start",
            name="ck_outcome_window_bounds",
        ),
        CheckConstraint(
            "status IN ('open', 'closed', 'reviewed')",
            name="ck_outcome_window_status",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_outcome_window_revision_positive",
        ),
        CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_outcome_window_title_nonempty",
        ),
        Index(
            "ix_outcome_windows_scope_status",
            "institution_id", "program_id", "status", "window_end",
        ),
    )


class IdpGroupMapping(Base):
    """AD-01: Versioned issuer/group-to-role/scope mapping with preview/publish/revoke."""

    __tablename__ = "idp_group_mappings"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    group_name: Mapped[str] = mapped_column(String(200), nullable=False)
    program_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    team_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    role: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft"
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    previewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    previewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    published_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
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
            name="fk_idp_group_mapping_institution",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_idp_group_mapping_program_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_idp_group_mapping_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_idp_group_mapping_team_scope",
        ),
        ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_creator",
        ),
        ForeignKeyConstraint(
            ["previewed_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_previewer",
        ),
        ForeignKeyConstraint(
            ["published_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_publisher",
        ),
        ForeignKeyConstraint(
            ["revoked_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_revoker",
        ),
        UniqueConstraint(
            "institution_id", "id",
            name="uq_idp_group_mapping_institution_id",
        ),
        CheckConstraint(
            "team_id IS NULL OR program_id IS NOT NULL",
            name="ck_idp_group_mapping_team_requires_program",
        ),
        CheckConstraint(
            "cohort_id IS NULL OR program_id IS NOT NULL",
            name="ck_idp_group_mapping_cohort_requires_program",
        ),
        CheckConstraint(
            "role IN ('counselor', 'program_owner', 'auditor', 'technical_operator')",
            name="ck_idp_group_mapping_role",
        ),
        CheckConstraint(
            "status IN ('draft', 'published', 'revoked')",
            name="ck_idp_group_mapping_status",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_idp_group_mapping_revision_positive",
        ),
        CheckConstraint(
            "length(trim(issuer)) > 0 AND length(trim(group_name)) > 0",
            name="ck_idp_group_mapping_nonempty",
        ),
        Index(
            "uq_active_published_idp_group_mapping",
            "institution_id",
            "issuer",
            "group_name",
            text("COALESCE(program_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("COALESCE(cohort_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("COALESCE(team_id, '')"),
            "role",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
        Index(
            "ix_idp_group_mapping_lookup",
            "institution_id", "issuer", "group_name", "status",
        ),
    )


class IdpGroupMappingEvent(Base):
    """Immutable audit log for IdP group mapping preview, publish, and revocation."""

    __tablename__ = "idp_group_mapping_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    mapping_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    snapshot: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "mapping_id"],
            ["idp_group_mappings.institution_id", "idp_group_mappings.id"],
            name="fk_idp_group_mapping_event_parent",
        ),
        ForeignKeyConstraint(
            ["actor_id"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_event_actor",
        ),
        UniqueConstraint(
            "institution_id", "mapping_id", "revision",
            name="uq_idp_group_mapping_event_revision",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_idp_group_mapping_event_revision_positive",
        ),
        CheckConstraint(
            "action IN ('draft_created', 'previewed', 'published', 'revoked')",
            name="ck_idp_group_mapping_event_action",
        ),
        Index(
            "ix_idp_group_mapping_events_time",
            "institution_id", "mapping_id", "occurred_at",
        ),
    )


class RetentionPolicy(Base):
    """Institution retention rules separating ephemeral caches from statutory ledgers."""

    __tablename__ = "retention_policies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    policy_key: Mapped[str] = mapped_column(
        String(80), nullable=False, default="default"
    )
    ephemeral_idempotency_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30
    )
    audit_ledger_retention_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=2555
    )
    targets_customer_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    updated_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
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
            name="fk_retention_policy_institution",
        ),
        ForeignKeyConstraint(
            ["updated_by"],
            ["user_identities.id"],
            name="fk_retention_policy_actor",
        ),
        UniqueConstraint(
            "institution_id", "policy_key",
            name="uq_retention_policy_institution_key",
        ),
        CheckConstraint(
            "ephemeral_idempotency_days >= 1",
            name="ck_retention_policy_ephemeral_days",
        ),
        CheckConstraint(
            "audit_ledger_retention_days >= 365",
            name="ck_retention_policy_audit_days",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_retention_policy_revision_positive",
        ),
    )


class OperationalReadinessRecord(Base):
    """Append-only operational validation measurements and rollout disposition log."""

    __tablename__ = "operational_readiness_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    record_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    targets_customer_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    provisional_targets: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    measured_metrics: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    evidence_reference: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    recorded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
            name="fk_readiness_record_institution",
        ),
        ForeignKeyConstraint(
            ["recorded_by"],
            ["user_identities.id"],
            name="fk_readiness_record_actor",
        ),
        CheckConstraint(
            "record_type IN ('load_benchmark', 'restore_drill', "
            "'retention_run', 'rollout_disposition')",
            name="ck_readiness_record_type",
        ),
        CheckConstraint(
            "status IN ('passed', 'failed', 'open', 'conditional', 'approved')",
            name="ck_readiness_record_status",
        ),
        Index(
            "ix_operational_readiness_inst_time",
            "institution_id", "record_type", "recorded_at",
        ),
    )

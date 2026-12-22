"""Institution-scoped operational controls for P1 C02."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class WorkloadQuotaPolicy(Base):
    """Explicit quota limits for one institution and workload."""

    __tablename__ = "workload_quota_policies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("institutions.id", name="fk_quota_policy_institution"),
        nullable=False,
    )
    workload_key: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    max_units: Mapped[int] = mapped_column(Integer, nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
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
        UniqueConstraint(
            "institution_id",
            "workload_key",
            name="uq_quota_policy_institution_workload",
        ),
        UniqueConstraint(
            "institution_id",
            "id",
            name="uq_quota_policy_institution_id",
        ),
        CheckConstraint("max_units > 0", name="ck_quota_policy_max_units"),
        CheckConstraint(
            "window_seconds > 0",
            name="ck_quota_policy_window_seconds",
        ),
        CheckConstraint("revision > 0", name="ck_quota_policy_revision"),
    )


class WorkloadQuotaUsage(Base):
    """Usage accounting for a fixed quota window."""

    __tablename__ = "workload_quota_usage"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    reserved_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        UniqueConstraint("institution_id", "id", name="uq_quota_usage_institution_id"),
        ForeignKeyConstraint(
            ["institution_id", "policy_id"],
            [
                "workload_quota_policies.institution_id",
                "workload_quota_policies.id",
            ],
            name="fk_quota_usage_institution_policy",
        ),
        UniqueConstraint(
            "policy_id",
            "window_start",
            name="uq_quota_usage_policy_window",
        ),
        CheckConstraint("used_units >= 0", name="ck_quota_usage_used"),
        CheckConstraint(
            "reserved_units >= 0",
            name="ck_quota_usage_reserved",
        ),
    )


class ConnectorRefreshRun(Base):
    """Auditable record of a connector source-refresh attempt."""

    __tablename__ = "connector_refresh_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    requested_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_identities.id", name="fk_refresh_requested_by"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="queued"
    )
    source_watermark: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    records_seen: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    records_created: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    records_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    failure_code: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "connector_id"],
            ["connectors.institution_id", "connectors.id"],
            name="fk_refresh_connector_institution",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_refresh_run_status",
        ),
        CheckConstraint("records_seen >= 0", name="ck_refresh_seen"),
        CheckConstraint("records_created >= 0", name="ck_refresh_created"),
        CheckConstraint("records_updated >= 0", name="ck_refresh_updated"),
        UniqueConstraint(
            "institution_id",
            "connector_id",
            "id",
            name="uq_refresh_run_institution_connector_id",
        ),
        UniqueConstraint(
            "institution_id",
            "id",
            name="uq_refresh_run_institution_id",
        ),
    )


class IdentityReconciliationProposal(Base):
    """Reviewable proposal concerning two existing OIDC identities.

    A proposal never links, merges, disables, or grants access to identities.
    """

    __tablename__ = "identity_reconciliation_proposals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "institutions.id",
            name="fk_identity_proposal_institution",
        ),
        nullable=False,
    )
    source_identity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_identities.id",
            name="fk_identity_proposal_source",
        ),
        nullable=False,
    )
    candidate_identity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_identities.id",
            name="fk_identity_proposal_candidate",
        ),
        nullable=False,
    )
    reason_code: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    evidence: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending"
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_identities.id",
            name="fk_identity_proposal_created_by",
        ),
        nullable=False,
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "user_identities.id",
            name="fk_identity_proposal_decided_by",
        ),
        nullable=True,
    )
    decision_reason: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        CheckConstraint(
            "source_identity_id <> candidate_identity_id",
            name="ck_identity_proposal_distinct_identities",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_identity_proposal_status",
        ),
    )


class QuotaPolicyBootstrapEvent(Base):
    """Immutable audit history for restricted demo quota provisioning."""

    __tablename__ = "quota_policy_bootstrap_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    institution_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("institutions.id"), nullable=False)
    policy_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("workload_quota_policies.id"), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("user_identities.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    old_max_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_max_units: Mapped[int] = mapped_column(Integer, nullable=False)
    old_window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_window_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    old_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    new_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    correlation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        UniqueConstraint("policy_id", "revision", name="uq_quota_bootstrap_event_policy_revision"),
        CheckConstraint("revision > 0", name="ck_quota_bootstrap_event_revision"),
    )

"""Institution-scoped P2 connected academic monitoring records."""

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


class ConnectorCheckpoint(Base):
    """Last durably processed position for an institution connector."""

    __tablename__ = "connector_checkpoints"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    source_watermark: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    last_successful_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    configuration_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    program_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "connector_id"],
            ["connectors.institution_id", "connectors.id"],
            name="fk_p2_checkpoint_connector_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "connector_id", "last_successful_run_id"],
            [
                "connector_refresh_runs.institution_id",
                "connector_refresh_runs.connector_id",
                "connector_refresh_runs.id",
            ],
            name="fk_p2_checkpoint_successful_run_scope",
        ),
        ForeignKeyConstraint(
            [
                "institution_id",
                "program_id",
                "configuration_id",
                "configuration_revision",
            ],
            [
                "configuration_revisions.institution_id",
                "configuration_revisions.program_id",
                "configuration_revisions.configuration_id",
                "configuration_revisions.revision",
            ],
            name="fk_p2_checkpoint_configuration_revision_scope",
        ),
        UniqueConstraint(
            "institution_id",
            "connector_id",
            name="uq_p2_checkpoint_institution_connector",
        ),
        CheckConstraint(
            """
            (
                configuration_id IS NULL
                AND configuration_revision IS NULL
                AND program_id IS NULL
            )
            OR
            (
                configuration_id IS NOT NULL
                AND configuration_revision IS NOT NULL
                AND program_id IS NOT NULL
                AND configuration_revision > 0
            )
            """,
            name="ck_p2_checkpoint_configuration_reference",
        ),
    )


class ConnectorQuarantineRecord(Base):
    """A source record withheld from normal processing for safe review."""

    __tablename__ = "connector_quarantine_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    refresh_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    external_event_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    source_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    reason_code: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    payload_digest: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    safe_record: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="quarantined"
    )
    replayed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "connector_id"],
            ["connectors.institution_id", "connectors.id"],
            name="fk_p2_quarantine_connector_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "connector_id", "refresh_run_id"],
            [
                "connector_refresh_runs.institution_id",
                "connector_refresh_runs.connector_id",
                "connector_refresh_runs.id",
            ],
            name="fk_p2_quarantine_refresh_run_scope",
        ),
        CheckConstraint(
            "source_revision IS NULL OR source_revision > 0",
            name="ck_p2_quarantine_source_revision",
        ),
        CheckConstraint(
            "length(payload_digest) = 64",
            name="ck_p2_quarantine_digest_length",
        ),
        CheckConstraint(
            "status IN ('quarantined', 'resolved', 'replayed', 'rejected')",
            name="ck_p2_quarantine_status",
        ),
        UniqueConstraint(
            "institution_id",
            "connector_id",
            "refresh_run_id",
            "payload_digest",
            name="uq_p2_quarantine_record_run_digest",
        ),
    )


class ConnectorFeedHealth(Base):
    """Current freshness state for one institution connector."""

    __tablename__ = "connector_feed_health"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="never_synced"
    )
    freshness_limit_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=86400
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_failure_code: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "connector_id"],
            ["connectors.institution_id", "connectors.id"],
            name="fk_p2_feed_health_connector_scope",
        ),
        UniqueConstraint(
            "institution_id",
            "connector_id",
            name="uq_p2_feed_health_institution_connector",
        ),
        CheckConstraint(
            "status IN ('never_synced', 'fresh', 'stale', 'failed')",
            name="ck_p2_feed_health_status",
        ),
        CheckConstraint(
            "freshness_limit_seconds > 0",
            name="ck_p2_feed_health_freshness_limit",
        ),
    )


class SupportPolicyRun(Base):
    """Auditable evaluation bound to an exact policy configuration revision."""

    __tablename__ = "support_policy_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    configuration_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    configuration_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    refresh_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="completed"
    )
    findings_generation_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    findings_generation_failure_code: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    evaluated_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    affected_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    result_summary: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "refresh_run_id"],
            [
                "connector_refresh_runs.institution_id",
                "connector_refresh_runs.id",
            ],
            name="fk_p2_policy_run_refresh_scope",
        ),
        ForeignKeyConstraint(
            [
                "institution_id",
                "program_id",
                "configuration_id",
                "configuration_revision",
            ],
            [
                "configuration_revisions.institution_id",
                "configuration_revisions.program_id",
                "configuration_revisions.configuration_id",
                "configuration_revisions.revision",
            ],
            name="fk_p2_policy_run_configuration_revision_scope",
        ),
        CheckConstraint(
            "configuration_revision > 0",
            name="ck_p2_policy_run_revision",
        ),
        CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_p2_policy_run_status",
        ),
        CheckConstraint(
            "evaluated_count >= 0 AND affected_count >= 0",
            name="ck_p2_policy_run_counts",
        ),
        CheckConstraint(
            "affected_count <= evaluated_count",
            name="ck_p2_policy_run_affected_count",
        ),
    )

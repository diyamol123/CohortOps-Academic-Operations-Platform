"""Persistent, institution-scoped workflow audit records."""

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
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


json_type = JSON().with_variant(JSONB(), "postgresql")


class WorkflowAuditRecord(Base):
    """Durable execution evidence with institution/program isolation."""

    __tablename__ = "workflow_audit_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    audit_reference: Mapped[str] = mapped_column(
        String(160), nullable=False, unique=True
    )
    workflow_id: Mapped[str] = mapped_column(
        String(100), nullable=False, unique=True
    )
    institution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    program_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    model_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    model_configuration_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    model_configuration_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    policy_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    policy_configuration_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    policy_configuration_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    input_reference: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    agent_sequence: Mapped[list] = mapped_column(
        json_type, nullable=False, default=list
    )
    agent_outputs: Mapped[list] = mapped_column(
        json_type, nullable=False, default=list
    )
    triggered_rules: Mapped[list] = mapped_column(
        json_type, nullable=False, default=list
    )
    final_recommendation: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )
    errors: Mapped[list] = mapped_column(
        json_type, nullable=False, default=list
    )
    node_trace: Mapped[list] = mapped_column(
        json_type, nullable=False, default=list
    )
    llm_metadata: Mapped[dict] = mapped_column(
        json_type, nullable=False, default=dict
    )

    __table_args__ = (
        CheckConstraint(
            "(institution_id IS NULL AND program_id IS NULL) OR "
            "(institution_id IS NOT NULL AND program_id IS NOT NULL)",
            name="ck_workflow_audit_scope_pair",
        ),
        CheckConstraint(
            """
            (
                policy_configuration_id IS NULL
                AND policy_configuration_revision IS NULL
                AND policy_configuration_hash IS NULL
            )
            OR
            (
                policy_configuration_id IS NOT NULL
                AND policy_configuration_revision IS NOT NULL
                AND policy_configuration_revision > 0
                AND policy_configuration_hash IS NOT NULL
                AND length(policy_configuration_hash) = 64
            )
            """,
            name="ck_workflow_audit_policy_reference",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_workflow_audit_program_scope",
        ),
        Index(
            "ix_workflow_audit_scope_timestamp",
            "institution_id",
            "program_id",
            "timestamp",
        ),
    )

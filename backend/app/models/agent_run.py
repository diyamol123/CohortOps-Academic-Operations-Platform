"""Durable, scope-bound execution records for P3 agent capabilities."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    UniqueConstraint,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class AgentRun(Base):
    """One deduplicated, version-bound P3 agent execution."""

    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )

    capability: Mapped[str] = mapped_column(String(40), nullable=False)

    cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    trigger_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    trigger_reference: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    configuration_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    configuration_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued"
    )
    failure_code: Mapped[str | None] = mapped_column(
        String(80), nullable=True
    )

    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("institution_id", "id", name="uq_agent_run_institution_id"),
        ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_agent_run_program_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_agent_run_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_agent_run_case_scope",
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
            name="fk_agent_run_configuration_revision",
        ),
        CheckConstraint(
            """
            (capability = 'cohort_investigation'
                AND cohort_id IS NOT NULL AND case_id IS NULL)
            OR
            (capability = 'learner_case_preparation'
                AND case_id IS NOT NULL AND cohort_id IS NULL)
            OR
            (capability = 'outcome_review'
                AND case_id IS NULL)
            """,
            name="ck_agent_run_capability_subject",
        ),
        CheckConstraint(
            "trigger_revision > 0",
            name="ck_agent_run_trigger_revision",
        ),
        CheckConstraint(
            "length(trigger_reference) > 0",
            name="ck_agent_run_trigger_reference",
        ),
        CheckConstraint(
            """
            (configuration_id IS NULL
                AND configuration_revision IS NULL
                AND configuration_hash IS NULL)
            OR
            (configuration_id IS NOT NULL
                AND configuration_revision IS NOT NULL
                AND configuration_revision > 0
                AND configuration_hash IS NOT NULL
                AND length(configuration_hash) = 64)
            """,
            name="ck_agent_run_configuration_reference",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'validated', 'fallback', 'failed')",
            name="ck_agent_run_status",
        ),
        CheckConstraint(
            "(started_at IS NULL) OR (started_at >= queued_at)",
            name="ck_agent_run_started_time",
        ),
        CheckConstraint(
            "(finished_at IS NULL) OR "
            "(started_at IS NOT NULL AND finished_at >= started_at)",
            name="ck_agent_run_finished_time",
        ),
        Index(
            "uq_agent_run_cohort_configured",
            "institution_id", "program_id", "capability",
            "cohort_id", "trigger_revision",
            "configuration_id", "configuration_revision",
            unique=True,
            postgresql_where=(
                "capability = 'cohort_investigation' "
                "AND cohort_id IS NOT NULL AND configuration_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_agent_run_cohort_unconfigured",
            "institution_id", "program_id", "capability",
            "cohort_id", "trigger_revision",
            unique=True,
            postgresql_where=(
                "capability = 'cohort_investigation' "
                "AND cohort_id IS NOT NULL AND configuration_id IS NULL"
            ),
        ),
        Index(
            "uq_agent_run_outcome_configured",
            "institution_id", "program_id", "capability",
            "trigger_reference", "trigger_revision",
            "configuration_id", "configuration_revision",
            unique=True,
            postgresql_where=(
                "capability = 'outcome_review' AND configuration_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_agent_run_outcome_unconfigured",
            "institution_id", "program_id", "capability",
            "trigger_reference", "trigger_revision",
            unique=True,
            postgresql_where=(
                "capability = 'outcome_review' AND configuration_id IS NULL"
            ),
        ),
        Index(
            "uq_agent_run_case_configured",
            "institution_id", "program_id", "capability",
            "case_id", "trigger_revision",
            "configuration_id", "configuration_revision",
            unique=True,
            postgresql_where="case_id IS NOT NULL AND configuration_id IS NOT NULL",
        ),
        Index(
            "uq_agent_run_case_unconfigured",
            "institution_id", "program_id", "capability",
            "case_id", "trigger_revision",
            unique=True,
            postgresql_where="case_id IS NOT NULL AND configuration_id IS NULL",
        ),
        Index(
            "ix_agent_run_scope_status",
            "institution_id", "program_id", "status", "queued_at",
        ),
    )

"""Immutable, evidence-linked learner case briefs for P3."""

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
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class CaseBrief(Base):
    """A deterministic, revision-bound case brief."""

    __tablename__ = "case_briefs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    case_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    generation_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="deterministic",
    )
    brief_content: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    evidence_refs: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_case_brief_case_scope",
        ),
        ForeignKeyConstraint(
            ["agent_run_id"],
            ["agent_runs.id"],
            name="fk_case_brief_agent_run",
        ),
        UniqueConstraint(
            "agent_run_id",
            name="uq_case_brief_agent_run",
        ),
        CheckConstraint(
            "case_revision > 0",
            name="ck_case_brief_revision_positive",
        ),
        CheckConstraint(
            "jsonb_typeof(brief_content) = 'object'",
            name="ck_case_brief_content_object",
        ),
        CheckConstraint(
            "jsonb_typeof(evidence_refs) = 'array'",
            name="ck_case_brief_evidence_array",
        ),
        Index(
            "ix_case_briefs_scope_case",
            "institution_id", "program_id", "case_id", "created_at",
        ),
    )

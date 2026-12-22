"""Immutable, non-authoritative provider explanations for P3 runs."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class AgentRunResult(Base):
    __tablename__ = "agent_run_results"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    deployment: Mapped[str] = mapped_column(String(100), nullable=False)
    explanation: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "agent_run_id"],
            ["agent_runs.institution_id", "agent_runs.id"],
            name="fk_agent_run_result_scope",
        ),
        UniqueConstraint(
            "agent_run_id",
            name="uq_agent_run_result_run",
        ),
        CheckConstraint(
            "length(provider) > 0 AND length(deployment) > 0",
            name="ck_agent_run_result_provider",
        ),
        CheckConstraint(
            "jsonb_typeof(explanation) = 'object'",
            name="ck_agent_run_result_explanation_object",
        ),
    )

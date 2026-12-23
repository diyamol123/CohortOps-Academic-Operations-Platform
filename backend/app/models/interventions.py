"""Approved learner interventions and measured outcome observations."""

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


class Intervention(Base):
    """Delivery record tied to an exact approved enrollment target."""

    __tablename__ = "interventions"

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
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    intervention_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    consent_status: Mapped[str] = mapped_column(
        String(30), nullable=False
    )
    consent_evidence: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    command_correlation_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    provider_correlation_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    delivery_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending"
    )
    delivery_detail: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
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
            [
                "institution_id", "program_id",
                "approval_id", "enrollment_id",
            ],
            [
                "proposal_approval_targets.institution_id",
                "proposal_approval_targets.program_id",
                "proposal_approval_targets.approval_id",
                "proposal_approval_targets.enrollment_id",
            ],
            name="fk_intervention_approved_target",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_intervention_case_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            [
                "enrollments.institution_id",
                "enrollments.program_id",
                "enrollments.id",
            ],
            name="fk_intervention_enrollment_scope",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_intervention_scope_id",
        ),
        CheckConstraint(
            "consent_status IN ('granted', 'not_required', 'denied', 'pending', 'revoked')",
            name="ck_intervention_consent_status",
        ),
        CheckConstraint(
            "delivery_status IN ('pending', 'queued', 'in_flight', 'sent', "
            "'delivered', 'unknown', 'failed', 'cancelled')",
            name="ck_intervention_delivery_status",
        ),
        CheckConstraint(
            "length(trim(intervention_type)) > 0",
            name="ck_intervention_type_nonempty",
        ),
    )


class OutcomeObservation(Base):
    """Time-windowed outcome measurement linked to an intervention."""

    __tablename__ = "outcome_observations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    intervention_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    observation_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    window_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    coverage_status: Mapped[str] = mapped_column(
        String(30), nullable=False
    )
    eligible_event_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    qualifying_event_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    measured_value: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    evidence: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "intervention_id"],
            [
                "interventions.institution_id",
                "interventions.program_id",
                "interventions.id",
            ],
            name="fk_outcome_observation_intervention_scope",
        ),
        CheckConstraint(
            "window_end >= window_start",
            name="ck_outcome_observation_window",
        ),
        CheckConstraint(
            "coverage_status IN ('complete', 'partial', 'incomplete', 'unknown')",
            name="ck_outcome_observation_coverage",
        ),
        CheckConstraint(
            "eligible_event_count >= 0 AND qualifying_event_count >= 0",
            name="ck_outcome_observation_counts_nonnegative",
        ),
        CheckConstraint(
            "qualifying_event_count <= eligible_event_count",
            name="ck_outcome_observation_qualifying_count",
        ),
        CheckConstraint(
            "length(trim(observation_type)) > 0",
            name="ck_outcome_observation_type_nonempty",
        ),
    )

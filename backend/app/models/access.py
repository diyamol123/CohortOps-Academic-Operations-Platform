"""OIDC identities, scoped access grants, and access audit history."""

import uuid

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class UserIdentity(Base):
    """A verified external identity, uniquely identified by issuer and subject."""

    __tablename__ = "user_identities"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        UniqueConstraint(
            "issuer", "subject", name="uq_user_identity_issuer_subject"
        ),
        CheckConstraint(
            "status IN ('active', 'disabled')",
            name="ck_user_identity_status",
        ),
    )


class AccessGrant(Base):
    """Current role and institution/program/team authorization."""

    __tablename__ = "access_grants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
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
        String(20), nullable=False, default="active"
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    granted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
            name="fk_access_grant_institution",
        ),
        ForeignKeyConstraint(
            ["user_id"],
            ["user_identities.id"],
            name="fk_access_grant_user",
        ),
        ForeignKeyConstraint(
            ["granted_by"],
            ["user_identities.id"],
            name="fk_access_grant_grantor",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_access_grant_program_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_access_grant_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "program_id", "team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_access_grant_team_scope",
        ),
        CheckConstraint(
            "team_id IS NULL OR program_id IS NOT NULL",
            name="ck_access_grant_team_requires_program",
        ),
        CheckConstraint(
            "cohort_id IS NULL OR program_id IS NOT NULL",
            name="ck_access_grant_cohort_requires_program",
        ),
        UniqueConstraint(
            "institution_id", "id",
            name="uq_access_grant_institution_id",
        ),
        CheckConstraint(
            "role IN ('counselor', 'program_owner', "
            "'academic_operations_manager', 'access_administrator', "
            "'configuration_administrator', 'auditor', "
            "'technical_operator')",
            name="ck_access_grant_role",
        ),
        CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_access_grant_status",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_access_grant_revision_positive",
        ),
        CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL) OR "
            "(status = 'revoked' AND revoked_at IS NOT NULL)",
            name="ck_access_grant_revocation_consistent",
        ),
        Index(
            "ix_access_grants_user_scope",
            "user_id", "institution_id", "status",
        ),
        Index(
            "uq_active_access_grant",
            "institution_id", "user_id",
            text("COALESCE(program_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("COALESCE(cohort_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("COALESCE(team_id, '')"),
            "role",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )


class AccessGrantEvent(Base):
    """Audit history for access grant and revocation decisions."""

    __tablename__ = "access_grant_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    grant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    old_role: Mapped[str | None] = mapped_column(
        String(60), nullable=True
    )
    new_role: Mapped[str | None] = mapped_column(
        String(60), nullable=True
    )
    old_program_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    new_program_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    old_cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    new_cohort_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    old_team_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    new_team_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    decision_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    reason: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "grant_id"],
            ["access_grants.institution_id", "access_grants.id"],
            name="fk_access_event_grant_scope",
        ),
        ForeignKeyConstraint(
            ["actor_id"],
            ["user_identities.id"],
            name="fk_access_event_actor",
        ),
        ForeignKeyConstraint(
            ["institution_id", "old_program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_access_event_old_program_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "new_program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_access_event_new_program_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "old_program_id", "old_cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_access_event_old_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "new_program_id", "new_cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_access_event_new_cohort_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "old_program_id", "old_team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_access_event_old_team_scope",
        ),
        ForeignKeyConstraint(
            ["institution_id", "new_program_id", "new_team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_access_event_new_team_scope",
        ),
        UniqueConstraint(
            "institution_id", "grant_id", "revision",
            name="uq_access_event_grant_revision",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_access_event_revision_positive",
        ),
        CheckConstraint(
            "action IN ('granted', 'revoked', 'changed')",
            name="ck_access_event_action",
        ),
        Index(
            "ix_access_events_grant_time",
            "institution_id", "grant_id", "decision_at",
        ),
    )

"""Immutable provider approval and revocation audit events."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class ProviderApprovalEvent(Base):
    __tablename__ = "provider_approval_events"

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
    content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    deployment: Mapped[str] = mapped_column(String(100), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    decision_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            [
                "institution_id", "program_id",
                "configuration_id", "configuration_revision",
            ],
            [
                "configuration_revisions.institution_id",
                "configuration_revisions.program_id",
                "configuration_revisions.configuration_id",
                "configuration_revisions.revision",
            ],
            name="fk_provider_approval_configuration_revision",
        ),
        ForeignKeyConstraint(
            ["actor_id"], ["user_identities.id"],
            name="fk_provider_approval_actor",
        ),
        CheckConstraint(
            "configuration_revision > 0",
            name="ck_provider_approval_revision_positive",
        ),
        CheckConstraint(
            "length(content_hash) = 64",
            name="ck_provider_approval_hash_length",
        ),
        CheckConstraint(
            "action IN ('approved', 'revoked')",
            name="ck_provider_approval_action",
        ),
        Index(
            "ix_provider_approval_snapshot",
            "institution_id", "program_id", "configuration_id",
            "configuration_revision", "decision_at",
        ),
    )

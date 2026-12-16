"""Auditable records for maintainer-approved synthetic identity recovery."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class IdentityRecoveryEvent(Base):
    """Immutable record of an approved identity issuer reconciliation."""

    __tablename__ = "identity_recovery_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    recovery_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    identity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_identities.id"),
        nullable=False,
    )
    operator_identity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_identities.id"),
        nullable=False,
    )
    old_issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    new_issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    approval_reference: Mapped[str] = mapped_column(String(500), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    execution_context: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        UniqueConstraint(
            "recovery_id",
            "identity_id",
            name="uq_identity_recovery_identity",
        ),
        CheckConstraint(
            "old_issuer <> new_issuer",
            name="ck_identity_recovery_issuer_changed",
        ),
        Index(
            "ix_identity_recovery_recorded_at",
            "recorded_at",
        ),
    )

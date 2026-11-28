"""Persistent idempotency records for safely replaying API commands."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Integer,
    String,
    UniqueConstraint,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    operation: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    request_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    response_status: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    response_body: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        UniqueConstraint(
            "institution_id",
            "actor_id",
            "operation",
            "idempotency_key",
            name="uq_idempotency_scope_actor_operation_key",
        ),
        Index(
            "ix_idempotency_created_at",
            "created_at",
        ),
    )

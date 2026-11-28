"""Versioned, institution-scoped operational configuration."""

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


class Configuration(Base):
    """Configuration aggregate with optimistic revision tracking."""

    __tablename__ = "configurations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    current_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    published_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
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
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_configuration_program_scope",
        ),
        ForeignKeyConstraint(
            ["created_by"], ["user_identities.id"],
            name="fk_configuration_creator",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_configuration_scope_id",
        ),
        CheckConstraint(
            "kind IN ('model', 'connector', 'policy', 'outreach')",
            name="ck_configuration_kind",
        ),
        CheckConstraint(
            "current_revision > 0",
            name="ck_configuration_current_revision_positive",
        ),
        CheckConstraint(
            "published_revision IS NULL OR published_revision > 0",
            name="ck_configuration_published_revision_positive",
        ),
    )


class ConfigurationRevision(Base):
    """Immutable-after-publication configuration revision and test record."""

    __tablename__ = "configuration_revisions"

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
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft"
    )
    content: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False, default=dict,
    )
    content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    credential_binding: Mapped[str | None] = mapped_column(
        String(300), nullable=True
    )
    tested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    tested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    test_result: Mapped[dict | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "configuration_id"],
            [
                "configurations.institution_id",
                "configurations.program_id",
                "configurations.id",
            ],
            name="fk_configuration_revision_parent_scope",
        ),
        ForeignKeyConstraint(
            ["tested_by"], ["user_identities.id"],
            name="fk_configuration_revision_tester",
        ),
        ForeignKeyConstraint(
            ["created_by"], ["user_identities.id"],
            name="fk_configuration_revision_creator",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "configuration_id", "revision",
            name="uq_configuration_revision_number",
        ),
        UniqueConstraint(
            "institution_id", "program_id", "configuration_id", "id",
            name="uq_configuration_revision_scope_id",
        ),
        CheckConstraint("revision > 0", name="ck_configuration_revision_positive"),
        CheckConstraint(
            "status IN ('draft', 'tested', 'published', 'superseded')",
            name="ck_configuration_revision_status",
        ),
        CheckConstraint(
            "length(content_hash) = 64",
            name="ck_configuration_revision_hash_length",
        ),
        CheckConstraint(
            "(tested_at IS NULL) = (tested_by IS NULL)",
            name="ck_configuration_revision_test_pair",
        ),
    )


class ConfigurationEvent(Base):
    """Redacted audit history for configuration lifecycle decisions."""

    __tablename__ = "configuration_events"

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
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    correlation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    decision_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    detail: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False, default=dict,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["institution_id", "program_id", "configuration_id"],
            [
                "configurations.institution_id",
                "configurations.program_id",
                "configurations.id",
            ],
            name="fk_configuration_event_parent_scope",
        ),
        ForeignKeyConstraint(
            ["actor_id"], ["user_identities.id"],
            name="fk_configuration_event_actor",
        ),
        CheckConstraint("revision > 0", name="ck_configuration_event_revision"),
        CheckConstraint(
            "action IN ('created', 'tested', 'published', 'rollback')",
            name="ck_configuration_event_action",
        ),
    )

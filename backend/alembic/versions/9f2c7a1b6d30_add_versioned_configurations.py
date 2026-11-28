"""Add versioned operational configurations and audit events."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "9f2c7a1b6d30"
down_revision: Union[str, Sequence[str], None] = "4f573659f291"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


json_type = sa.JSON().with_variant(
    postgresql.JSONB(astext_type=sa.Text()), "postgresql"
)


def upgrade() -> None:
    op.create_table(
        "configurations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("institution_id", sa.UUID(), nullable=False),
        sa.Column("program_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("published_revision", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('model', 'connector', 'policy', 'outreach')",
            name="ck_configuration_kind",
        ),
        sa.CheckConstraint(
            "current_revision > 0",
            name="ck_configuration_current_revision_positive",
        ),
        sa.CheckConstraint(
            "published_revision IS NULL OR published_revision > 0",
            name="ck_configuration_published_revision_positive",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_configuration_program_scope",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_configuration_creator",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_configuration_scope_id",
        ),
    )

    op.create_table(
        "configuration_revisions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("institution_id", sa.UUID(), nullable=False),
        sa.Column("program_id", sa.UUID(), nullable=False),
        sa.Column("configuration_id", sa.UUID(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("content", json_type, nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("credential_binding", sa.String(length=300), nullable=True),
        sa.Column("tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tested_by", sa.UUID(), nullable=True),
        sa.Column("test_result", json_type, nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_configuration_revision_positive",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'tested', 'published', 'superseded')",
            name="ck_configuration_revision_status",
        ),
        sa.CheckConstraint(
            "length(content_hash) = 64",
            name="ck_configuration_revision_hash_length",
        ),
        sa.CheckConstraint(
            "(tested_at IS NULL) = (tested_by IS NULL)",
            name="ck_configuration_revision_test_pair",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "configuration_id"],
            [
                "configurations.institution_id",
                "configurations.program_id",
                "configurations.id",
            ],
            name="fk_configuration_revision_parent_scope",
        ),
        sa.ForeignKeyConstraint(
            ["tested_by"],
            ["user_identities.id"],
            name="fk_configuration_revision_tester",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_configuration_revision_creator",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "institution_id", "program_id", "configuration_id", "revision",
            name="uq_configuration_revision_number",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "configuration_id", "id",
            name="uq_configuration_revision_scope_id",
        ),
    )

    op.create_table(
        "configuration_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("institution_id", sa.UUID(), nullable=False),
        sa.Column("program_id", sa.UUID(), nullable=False),
        sa.Column("configuration_id", sa.UUID(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("correlation_id", sa.UUID(), nullable=False),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detail", json_type, nullable=False),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_configuration_event_revision",
        ),
        sa.CheckConstraint(
            "action IN ('created', 'tested', 'published', 'rollback')",
            name="ck_configuration_event_action",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "configuration_id"],
            [
                "configurations.institution_id",
                "configurations.program_id",
                "configurations.id",
            ],
            name="fk_configuration_event_parent_scope",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["user_identities.id"],
            name="fk_configuration_event_actor",
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("configuration_events")
    op.drop_table("configuration_revisions")
    op.drop_table("configurations")

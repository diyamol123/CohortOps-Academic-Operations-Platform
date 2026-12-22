"""Add immutable provider approval audit events."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d4a7b91c2e60"
down_revision = "c91e6a2b7d40"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "provider_approval_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("configuration_revision", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("deployment", sa.String(100), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),

        sa.ForeignKeyConstraint(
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
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["user_identities.id"],
            name="fk_provider_approval_actor",
        ),
        sa.CheckConstraint(
            "configuration_revision > 0",
            name="ck_provider_approval_revision_positive",
        ),
        sa.CheckConstraint(
            "length(content_hash) = 64",
            name="ck_provider_approval_hash_length",
        ),
        sa.CheckConstraint(
            "action IN ('approved', 'revoked')",
            name="ck_provider_approval_action",
        ),
    )

    op.create_index(
        "ix_provider_approval_snapshot",
        "provider_approval_events",
        [
            "institution_id", "program_id", "configuration_id",
            "configuration_revision", "decision_at",
        ],
    )

    op.execute("""
        CREATE TRIGGER trg_provider_approval_events_immutable
        BEFORE UPDATE OR DELETE ON provider_approval_events
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation()
    """)


def downgrade():
    op.execute("""
        DROP TRIGGER IF EXISTS trg_provider_approval_events_immutable
        ON provider_approval_events
    """)
    op.drop_index(
        "ix_provider_approval_snapshot",
        table_name="provider_approval_events",
    )
    op.drop_table("provider_approval_events")

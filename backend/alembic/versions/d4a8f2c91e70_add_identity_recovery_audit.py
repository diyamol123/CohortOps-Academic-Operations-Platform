"""Add immutable audit records for approved identity recovery."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d4a8f2c91e70"
down_revision = "c2e4f7a9b613"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "identity_recovery_events",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True),
            primary_key=True, nullable=False
        ),
        sa.Column(
            "recovery_id", postgresql.UUID(as_uuid=True),
            nullable=False
        ),
        sa.Column(
            "identity_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_identities.id"), nullable=False
        ),
        sa.Column(
            "operator_identity_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_identities.id"), nullable=False
        ),
        sa.Column("old_issuer", sa.String(500), nullable=False),
        sa.Column("new_issuer", sa.String(500), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("approval_reference", sa.String(500), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("execution_context", sa.String(100), nullable=False),
        sa.Column(
            "recorded_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "recovery_id", "identity_id",
            name="uq_identity_recovery_identity"
        ),
        sa.CheckConstraint(
            "old_issuer <> new_issuer",
            name="ck_identity_recovery_issuer_changed"
        ),
    )
    op.create_index(
        "ix_identity_recovery_recorded_at",
        "identity_recovery_events",
        ["recorded_at"],
    )


def downgrade():
    op.drop_index(
        "ix_identity_recovery_recorded_at",
        table_name="identity_recovery_events",
    )
    op.drop_table("identity_recovery_events")

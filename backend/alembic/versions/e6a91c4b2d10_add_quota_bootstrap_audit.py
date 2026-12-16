"""Add immutable audit records for restricted quota provisioning."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e6a91c4b2d10"
down_revision = "d4a8f2c91e70"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "quota_policy_bootstrap_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("institutions.id"), nullable=False),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workload_quota_policies.id"), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("user_identities.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("old_max_units", sa.Integer(), nullable=True),
        sa.Column("new_max_units", sa.Integer(), nullable=False),
        sa.Column("old_window_seconds", sa.Integer(), nullable=True),
        sa.Column("new_window_seconds", sa.Integer(), nullable=False),
        sa.Column("old_enabled", sa.Boolean(), nullable=True),
        sa.Column("new_enabled", sa.Boolean(), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("policy_id", "revision", name="uq_quota_bootstrap_event_policy_revision"),
        sa.CheckConstraint("revision > 0", name="ck_quota_bootstrap_event_revision"),
    )


def downgrade():
    op.drop_table("quota_policy_bootstrap_events")

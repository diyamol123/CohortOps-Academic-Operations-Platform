"""Add idempotent quota reservations for P3 agent runs."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e2b7c91a4d60"
down_revision = "d4a7b91c2e60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_unique_constraint(
        "uq_agent_run_institution_id", "agent_runs",
        ["institution_id", "id"],
    )
    op.create_unique_constraint(
        "uq_quota_usage_institution_id", "workload_quota_usage",
        ["institution_id", "id"],
    )
    op.create_table(
        "agent_run_quota_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("usage_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "agent_run_id"],
            ["agent_runs.institution_id", "agent_runs.id"],
            name="fk_agent_run_quota_run_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "usage_id"],
            ["workload_quota_usage.institution_id", "workload_quota_usage.id"],
            name="fk_agent_run_quota_usage_scope",
        ),
        sa.UniqueConstraint(
            "agent_run_id", name="uq_agent_run_quota_reservation_run"
        ),
        sa.CheckConstraint("units > 0", name="ck_agent_run_quota_units"),
        sa.CheckConstraint(
            "status IN ('reserved', 'consumed', 'released')",
            name="ck_agent_run_quota_status",
        ),
    )
    op.create_index(
        "ix_agent_run_quota_institution_status",
        "agent_run_quota_reservations",
        ["institution_id", "status"],
    )


def downgrade():
    op.drop_index(
        "ix_agent_run_quota_institution_status",
        table_name="agent_run_quota_reservations",
    )
    op.drop_table("agent_run_quota_reservations")
    op.drop_constraint("uq_quota_usage_institution_id", "workload_quota_usage", type_="unique")
    op.drop_constraint("uq_agent_run_institution_id", "agent_runs", type_="unique")

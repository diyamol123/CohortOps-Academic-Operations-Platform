"""Add durable P3 findings generation status to P2 policy runs."""

from alembic import op
import sqlalchemy as sa

revision = "c91e6a2b7d40"
down_revision = "b42c7d9e1f30"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "support_policy_runs",
        sa.Column(
            "findings_generation_status",
            sa.String(length=20),
            nullable=False,
            server_default="pending",
        ),
    )
    op.add_column(
        "support_policy_runs",
        sa.Column(
            "findings_generation_failure_code",
            sa.String(length=100),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_p2_policy_run_findings_generation_status",
        "support_policy_runs",
        "findings_generation_status IN ('pending', 'completed', 'failed')",
    )


def downgrade():
    op.drop_constraint(
        "ck_p2_policy_run_findings_generation_status",
        "support_policy_runs",
        type_="check",
    )
    op.drop_column("support_policy_runs", "findings_generation_failure_code")
    op.drop_column("support_policy_runs", "findings_generation_status")

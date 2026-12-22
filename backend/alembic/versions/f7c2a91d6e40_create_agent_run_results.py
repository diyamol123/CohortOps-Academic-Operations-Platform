"""Create immutable provider explanation records for P3 runs."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f7c2a91d6e40"
down_revision = "e2b7c91a4d60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_run_results",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "institution_id", postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "agent_run_id", postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("deployment", sa.String(100), nullable=False),
        sa.Column("explanation", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "agent_run_id"],
            ["agent_runs.institution_id", "agent_runs.id"],
            name="fk_agent_run_result_scope",
        ),
        sa.UniqueConstraint(
            "agent_run_id",
            name="uq_agent_run_result_run",
        ),
        sa.CheckConstraint(
            "length(provider) > 0 AND length(deployment) > 0",
            name="ck_agent_run_result_provider",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(explanation) = 'object'",
            name="ck_agent_run_result_explanation_object",
        ),
    )

    op.create_index(
        "ix_agent_run_results_institution_created",
        "agent_run_results",
        ["institution_id", "created_at"],
    )

    op.execute("""
        CREATE TRIGGER trg_agent_run_results_immutable
        BEFORE UPDATE OR DELETE ON agent_run_results
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation();
    """)


def downgrade():
    op.execute(
        "DROP TRIGGER IF EXISTS trg_agent_run_results_immutable "
        "ON agent_run_results"
    )
    op.drop_index(
        "ix_agent_run_results_institution_created",
        table_name="agent_run_results",
    )
    op.drop_table("agent_run_results")

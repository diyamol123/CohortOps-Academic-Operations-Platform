"""Create immutable, scoped P3 case briefs."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d91e7a4c2b60"
down_revision = "c7d82a91e4b3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "case_briefs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("case_revision", sa.Integer(), nullable=False),
        sa.Column("generation_mode", sa.String(30), nullable=False),
        sa.Column("brief_content", postgresql.JSONB(), nullable=False),
        sa.Column("evidence_refs", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_case_brief_case_scope",
        ),
        sa.ForeignKeyConstraint(
            ["agent_run_id"],
            ["agent_runs.id"],
            name="fk_case_brief_agent_run",
        ),
        sa.UniqueConstraint(
            "agent_run_id", name="uq_case_brief_agent_run"
        ),
        sa.CheckConstraint(
            "case_revision > 0",
            name="ck_case_brief_revision_positive",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(brief_content) = 'object'",
            name="ck_case_brief_content_object",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(evidence_refs) = 'array'",
            name="ck_case_brief_evidence_array",
        ),
    )

    op.create_index(
        "ix_case_briefs_scope_case",
        "case_briefs",
        ["institution_id", "program_id", "case_id", "created_at"],
    )

    op.execute("""
        CREATE TRIGGER trg_case_briefs_immutable
        BEFORE UPDATE OR DELETE ON case_briefs
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation();
    """)


def downgrade():
    op.execute(
        "DROP TRIGGER IF EXISTS trg_case_briefs_immutable ON case_briefs"
    )
    op.drop_index("ix_case_briefs_scope_case", table_name="case_briefs")
    op.drop_table("case_briefs")

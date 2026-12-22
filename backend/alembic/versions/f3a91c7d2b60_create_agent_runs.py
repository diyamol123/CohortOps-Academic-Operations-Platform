"""Create durable, scoped P3 agent execution records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f3a91c7d2b60"
down_revision = "e6a91c4b2d10"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("capability", sa.String(40), nullable=False),
        sa.Column("cohort_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("trigger_revision", sa.Integer(), nullable=False),
        sa.Column("trigger_reference", sa.String(200), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("configuration_revision", sa.Integer(), nullable=True),
        sa.Column("configuration_hash", sa.String(64), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("failure_code", sa.String(80), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),

        sa.ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_agent_run_program_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_agent_run_cohort_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_agent_run_case_scope",
        ),
        sa.ForeignKeyConstraint(
            [
                "institution_id",
                "program_id",
                "configuration_id",
                "configuration_revision",
            ],
            [
                "configuration_revisions.institution_id",
                "configuration_revisions.program_id",
                "configuration_revisions.configuration_id",
                "configuration_revisions.revision",
            ],
            name="fk_agent_run_configuration_revision",
        ),
        sa.CheckConstraint(
            """
            (capability = 'cohort_investigation'
                AND cohort_id IS NOT NULL AND case_id IS NULL)
            OR
            (capability = 'learner_case_preparation'
                AND case_id IS NOT NULL AND cohort_id IS NULL)
            """,
            name="ck_agent_run_capability_subject",
        ),
        sa.CheckConstraint(
            "trigger_revision > 0",
            name="ck_agent_run_trigger_revision",
        ),
        sa.CheckConstraint(
            "length(trigger_reference) > 0",
            name="ck_agent_run_trigger_reference",
        ),
        sa.CheckConstraint(
            """
            (configuration_id IS NULL
                AND configuration_revision IS NULL
                AND configuration_hash IS NULL)
            OR
            (configuration_id IS NOT NULL
                AND configuration_revision IS NOT NULL
                AND configuration_revision > 0
                AND configuration_hash IS NOT NULL
                AND length(configuration_hash) = 64)
            """,
            name="ck_agent_run_configuration_reference",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'validated', 'fallback', 'failed')",
            name="ck_agent_run_status",
        ),
        sa.CheckConstraint(
            "(started_at IS NULL) OR (started_at >= queued_at)",
            name="ck_agent_run_started_time",
        ),
        sa.CheckConstraint(
            "(finished_at IS NULL) OR "
            "(started_at IS NOT NULL AND finished_at >= started_at)",
            name="ck_agent_run_finished_time",
        ),
    )

    op.create_index(
        "uq_agent_run_cohort_configured",
        "agent_runs",
        [
            "institution_id", "program_id", "capability",
            "cohort_id", "trigger_revision",
            "configuration_id", "configuration_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "cohort_id IS NOT NULL AND configuration_id IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_cohort_unconfigured",
        "agent_runs",
        [
            "institution_id", "program_id", "capability",
            "cohort_id", "trigger_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "cohort_id IS NOT NULL AND configuration_id IS NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_case_configured",
        "agent_runs",
        [
            "institution_id", "program_id", "capability",
            "case_id", "trigger_revision",
            "configuration_id", "configuration_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "case_id IS NOT NULL AND configuration_id IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_case_unconfigured",
        "agent_runs",
        [
            "institution_id", "program_id", "capability",
            "case_id", "trigger_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "case_id IS NOT NULL AND configuration_id IS NULL"
        ),
    )
    op.create_index(
        "ix_agent_run_scope_status",
        "agent_runs",
        ["institution_id", "program_id", "status", "queued_at"],
    )


def downgrade():
    op.drop_index("ix_agent_run_scope_status", table_name="agent_runs")
    op.drop_index("uq_agent_run_case_unconfigured", table_name="agent_runs")
    op.drop_index("uq_agent_run_case_configured", table_name="agent_runs")
    op.drop_index("uq_agent_run_cohort_unconfigured", table_name="agent_runs")
    op.drop_index("uq_agent_run_cohort_configured", table_name="agent_runs")
    op.drop_table("agent_runs")

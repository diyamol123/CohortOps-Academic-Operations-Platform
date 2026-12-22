"""Extend P3 trigger outbox for cohort investigation."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b42c7d9e1f30"
down_revision = "a31f6e8c2d40"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "p3_trigger_outbox",
        sa.Column("cohort_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "p3_trigger_outbox",
        sa.Column("source_signal_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "p3_trigger_outbox",
        sa.Column("trigger_revision", sa.Integer(), nullable=True),
    )

    op.execute("""
        UPDATE p3_trigger_outbox AS o
        SET trigger_revision = e.revision
        FROM case_events AS e
        WHERE o.source_event_id = e.id
    """)

    op.alter_column(
        "p3_trigger_outbox", "trigger_revision",
        existing_type=sa.Integer(), nullable=False,
    )
    op.alter_column(
        "p3_trigger_outbox", "case_id",
        existing_type=postgresql.UUID(as_uuid=True), nullable=True,
    )
    op.alter_column(
        "p3_trigger_outbox", "source_event_id",
        existing_type=postgresql.UUID(as_uuid=True), nullable=True,
    )

    op.create_foreign_key(
        "fk_p3_outbox_cohort_scope", "p3_trigger_outbox", "cohorts",
        ["institution_id", "program_id", "cohort_id"],
        ["institution_id", "program_id", "id"],
    )
    op.create_foreign_key(
        "fk_p3_outbox_source_signal_scope", "p3_trigger_outbox", "signals",
        ["institution_id", "program_id", "source_signal_id"],
        ["institution_id", "program_id", "id"],
    )
    op.create_unique_constraint(
        "uq_p3_outbox_signal_capability", "p3_trigger_outbox",
        ["source_signal_id", "capability"],
    )

    op.drop_constraint(
        "ck_p3_outbox_capability", "p3_trigger_outbox", type_="check"
    )
    op.create_check_constraint(
        "ck_p3_outbox_capability", "p3_trigger_outbox",
        "capability IN ('learner_case_preparation', 'cohort_investigation')",
    )
    op.create_check_constraint(
        "ck_p3_outbox_trigger_revision", "p3_trigger_outbox",
        "trigger_revision > 0",
    )
    op.create_check_constraint(
        "ck_p3_outbox_trigger_subject", "p3_trigger_outbox",
        """
        (
            capability = 'learner_case_preparation'
            AND case_id IS NOT NULL AND source_event_id IS NOT NULL
            AND cohort_id IS NULL AND source_signal_id IS NULL
        )
        OR
        (
            capability = 'cohort_investigation'
            AND cohort_id IS NOT NULL AND source_signal_id IS NOT NULL
            AND case_id IS NULL AND source_event_id IS NULL
        )
        """,
    )


def downgrade():
    op.drop_constraint(
        "ck_p3_outbox_trigger_subject", "p3_trigger_outbox", type_="check"
    )
    op.drop_constraint(
        "ck_p3_outbox_trigger_revision", "p3_trigger_outbox", type_="check"
    )
    op.drop_constraint(
        "ck_p3_outbox_capability", "p3_trigger_outbox", type_="check"
    )
    op.create_check_constraint(
        "ck_p3_outbox_capability", "p3_trigger_outbox",
        "capability IN ('learner_case_preparation')",
    )
    op.drop_constraint(
        "uq_p3_outbox_signal_capability", "p3_trigger_outbox", type_="unique"
    )
    op.drop_constraint(
        "fk_p3_outbox_source_signal_scope", "p3_trigger_outbox", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_p3_outbox_cohort_scope", "p3_trigger_outbox", type_="foreignkey"
    )
    op.execute("""
        DELETE FROM p3_trigger_outbox
        WHERE capability = 'cohort_investigation'
    """)
    op.alter_column(
        "p3_trigger_outbox", "case_id",
        existing_type=postgresql.UUID(as_uuid=True), nullable=False,
    )
    op.alter_column(
        "p3_trigger_outbox", "source_event_id",
        existing_type=postgresql.UUID(as_uuid=True), nullable=False,
    )
    op.drop_column("p3_trigger_outbox", "trigger_revision")
    op.drop_column("p3_trigger_outbox", "source_signal_id")
    op.drop_column("p3_trigger_outbox", "cohort_id")

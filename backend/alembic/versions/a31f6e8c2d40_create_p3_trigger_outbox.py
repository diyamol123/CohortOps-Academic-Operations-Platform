"""Create durable P3 trigger outbox."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a31f6e8c2d40"
down_revision = "d91e7a4c2b60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "p3_trigger_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("capability", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("defer_reason", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_event_id"], ["case_events.id"],
            name="fk_p3_outbox_source_event",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            ["support_cases.institution_id", "support_cases.program_id", "support_cases.id"],
            name="fk_p3_outbox_case_scope",
        ),
        sa.UniqueConstraint(
            "source_event_id", "capability",
            name="uq_p3_outbox_event_capability",
        ),
        sa.CheckConstraint(
            "capability IN ('learner_case_preparation')",
            name="ck_p3_outbox_capability",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'deferred', 'processed', 'failed')",
            name="ck_p3_outbox_status",
        ),
    )
    op.create_index(
        "ix_p3_outbox_dispatch",
        "p3_trigger_outbox",
        ["institution_id", "program_id", "status", "created_at"],
    )


def downgrade():
    op.drop_index("ix_p3_outbox_dispatch", table_name="p3_trigger_outbox")
    op.drop_table("p3_trigger_outbox")

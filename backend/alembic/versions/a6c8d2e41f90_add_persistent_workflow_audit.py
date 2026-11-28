"""Add persistent institution-scoped workflow audit records."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a6c8d2e41f90"
down_revision: Union[str, Sequence[str], None] = "9f2c7a1b6d30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


json_type = sa.JSON().with_variant(
    postgresql.JSONB(astext_type=sa.Text()), "postgresql"
)


def upgrade() -> None:
    op.create_table(
        "workflow_audit_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("audit_reference", sa.String(length=160), nullable=False),
        sa.Column("workflow_id", sa.String(length=100), nullable=False),
        sa.Column("institution_id", sa.UUID(), nullable=True),
        sa.Column("program_id", sa.UUID(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("input_reference", sa.String(length=200), nullable=True),
        sa.Column("agent_sequence", json_type, nullable=False),
        sa.Column("agent_outputs", json_type, nullable=False),
        sa.Column("triggered_rules", json_type, nullable=False),
        sa.Column("final_recommendation", json_type, nullable=False),
        sa.Column("errors", json_type, nullable=False),
        sa.Column("node_trace", json_type, nullable=False),
        sa.Column("llm_metadata", json_type, nullable=False),
        sa.CheckConstraint(
            "(institution_id IS NULL AND program_id IS NULL) OR "
            "(institution_id IS NOT NULL AND program_id IS NOT NULL)",
            name="ck_workflow_audit_scope_pair",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_workflow_audit_program_scope",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "audit_reference", name="uq_workflow_audit_reference"
        ),
        sa.UniqueConstraint(
            "workflow_id", name="uq_workflow_audit_workflow_id"
        ),
    )
    op.create_index(
        "ix_workflow_audit_scope_timestamp",
        "workflow_audit_records",
        ["institution_id", "program_id", "timestamp"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workflow_audit_scope_timestamp",
        table_name="workflow_audit_records",
    )
    op.drop_table("workflow_audit_records")

"""Pin workflow audits to the exact model configuration revision."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7b41c9e2a60"
down_revision: Union[str, Sequence[str], None] = "a6c8d2e41f90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "workflow_audit_records",
        sa.Column("model_configuration_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "workflow_audit_records",
        sa.Column("model_configuration_revision", sa.Integer(), nullable=True),
    )
    op.add_column(
        "workflow_audit_records",
        sa.Column("model_configuration_hash", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workflow_audit_records", "model_configuration_hash")
    op.drop_column("workflow_audit_records", "model_configuration_revision")
    op.drop_column("workflow_audit_records", "model_configuration_id")

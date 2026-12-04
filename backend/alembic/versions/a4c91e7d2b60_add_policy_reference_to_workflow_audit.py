"""add_policy_reference_to_workflow_audit

Revision ID: a4c91e7d2b60
Revises: 008e817f24b8
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4c91e7d2b60"
down_revision: Union[str, Sequence[str], None] = "008e817f24b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "workflow_audit_records",
        sa.Column("policy_configuration_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "workflow_audit_records",
        sa.Column("policy_configuration_revision", sa.Integer(), nullable=True),
    )
    op.add_column(
        "workflow_audit_records",
        sa.Column("policy_configuration_hash", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_workflow_audit_policy_reference",
        "workflow_audit_records",
        """
        (
            policy_configuration_id IS NULL
            AND policy_configuration_revision IS NULL
            AND policy_configuration_hash IS NULL
        )
        OR
        (
            policy_configuration_id IS NOT NULL
            AND policy_configuration_revision IS NOT NULL
            AND policy_configuration_revision > 0
            AND policy_configuration_hash IS NOT NULL
            AND length(policy_configuration_hash) = 64
        )
        """,
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_workflow_audit_policy_reference",
        "workflow_audit_records",
        type_="check",
    )
    op.drop_column("workflow_audit_records", "policy_configuration_hash")
    op.drop_column("workflow_audit_records", "policy_configuration_revision")
    op.drop_column("workflow_audit_records", "policy_configuration_id")

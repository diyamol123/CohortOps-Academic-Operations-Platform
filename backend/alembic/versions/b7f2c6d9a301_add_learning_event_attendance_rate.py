"""add explicit attendance rate to learning event revisions

Revision ID: b7f2c6d9a301
Revises: a4c91e7d2b60
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7f2c6d9a301"
down_revision: Union[str, Sequence[str], None] = "a4c91e7d2b60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "learning_event_revisions",
        sa.Column("attendance_rate", sa.Numeric(5, 2), nullable=True),
    )
    op.create_check_constraint(
        "ck_learning_event_attendance_rate_range",
        "learning_event_revisions",
        "attendance_rate IS NULL OR (attendance_rate >= 0 AND attendance_rate <= 100)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_learning_event_attendance_rate_range",
        "learning_event_revisions",
        type_="check",
    )
    op.drop_column("learning_event_revisions", "attendance_rate")

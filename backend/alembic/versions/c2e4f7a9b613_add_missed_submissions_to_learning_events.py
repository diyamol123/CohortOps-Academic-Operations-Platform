"""Add missed-submission counts to learning event revisions."""

from alembic import op
import sqlalchemy as sa


revision = "c2e4f7a9b613"
down_revision = "b7f2c6d9a301"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "learning_event_revisions",
        sa.Column("missed_submissions", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_learning_event_missed_submissions_nonnegative",
        "learning_event_revisions",
        "missed_submissions IS NULL OR missed_submissions >= 0",
    )


def downgrade():
    op.drop_constraint(
        "ck_learning_event_missed_submissions_nonnegative",
        "learning_event_revisions",
        type_="check",
    )
    op.drop_column("learning_event_revisions", "missed_submissions")

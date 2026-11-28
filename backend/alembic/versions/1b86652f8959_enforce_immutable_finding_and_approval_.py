"""Enforce immutable finding and approval records."""

from typing import Sequence, Union

from alembic import op

revision: str = "1b86652f8959"
down_revision: Union[str, Sequence[str], None] = "0619122d645f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_immutable_record_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Records in % are immutable', TG_TABLE_NAME
                USING ERRCODE = '55000';
        END;
        $$;
    """)

    for table, trigger in (
        ("finding_memberships", "trg_finding_memberships_immutable"),
        ("proposal_approvals", "trg_proposal_approvals_immutable"),
        ("proposal_approval_targets", "trg_proposal_approval_targets_immutable"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION prevent_immutable_record_mutation();
        """)


def downgrade() -> None:
    for table, trigger in (
        ("proposal_approval_targets", "trg_proposal_approval_targets_immutable"),
        ("proposal_approvals", "trg_proposal_approvals_immutable"),
        ("finding_memberships", "trg_finding_memberships_immutable"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")

    op.execute("DROP FUNCTION IF EXISTS prevent_immutable_record_mutation()")

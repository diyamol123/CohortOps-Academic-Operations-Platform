"""Protect finding revisions from mutation."""

from alembic import op

revision = "c7d82a91e4b3"
down_revision = "f3a91c7d2b60"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TRIGGER trg_finding_revisions_immutable
        BEFORE UPDATE OR DELETE ON finding_revisions
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation();
    """)


def downgrade():
    op.execute("""
        DROP TRIGGER IF EXISTS
        trg_finding_revisions_immutable ON finding_revisions;
    """)

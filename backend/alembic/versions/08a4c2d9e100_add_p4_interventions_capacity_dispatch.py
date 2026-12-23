"""Add P4 consent, bound action commands, leased targets, and delivery attempts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "08a4c2d9e100"
down_revision = "f7c2a91d6e40"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_intervention_consent_status", "interventions", type_="check")
    op.create_check_constraint(
        "ck_intervention_consent_status",
        "interventions",
        "consent_status IN ('granted', 'not_required', 'denied', 'pending', 'revoked')",
    )
    op.drop_constraint("ck_intervention_delivery_status", "interventions", type_="check")
    op.create_check_constraint(
        "ck_intervention_delivery_status",
        "interventions",
        "delivery_status IN ('pending', 'queued', 'in_flight', 'sent', 'delivered', 'unknown', 'failed', 'cancelled')",
    )

    op.create_table(
        "learner_consents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("enrollment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(40), nullable=False),
        sa.Column("consent_status", sa.String(30), nullable=False),
        sa.Column("recipient_destination", sa.String(200), nullable=True),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "enrollment_id"],
            ["enrollments.institution_id", "enrollments.program_id", "enrollments.id"],
            name="fk_learner_consent_enrollment_scope",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["user_identities.id"],
            name="fk_learner_consent_actor",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "enrollment_id", "channel",
            name="uq_learner_consent_enrollment_channel",
        ),
        sa.CheckConstraint(
            "consent_status IN ('granted', 'denied', 'pending', 'revoked')",
            name="ck_learner_consent_status",
        ),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_learner_consent_revision_positive",
        ),
    )

    op.create_table(
        "action_commands",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_revision", sa.Integer(), nullable=False),
        sa.Column("command_key", sa.String(200), nullable=False),
        sa.Column("command_type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("outreach_config_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("outreach_config_revision", sa.Integer(), nullable=True),
        sa.Column("outreach_content_hash", sa.String(64), nullable=True),
        sa.Column("playbook_key", sa.String(100), nullable=True),
        sa.Column("channel", sa.String(40), nullable=True),
        sa.Column("template_version", sa.String(40), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "approval_id"],
            [
                "proposal_approvals.institution_id",
                "proposal_approvals.program_id",
                "proposal_approvals.id",
            ],
            name="fk_action_command_approval_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "proposal_id"],
            ["proposals.institution_id", "proposals.program_id", "proposals.id"],
            name="fk_action_command_proposal_scope",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_action_command_creator",
        ),
        sa.UniqueConstraint(
            "institution_id", "command_key",
            name="uq_action_command_idempotency_key",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "approval_id",
            name="uq_action_command_approval",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_action_command_scope_id",
        ),
        sa.CheckConstraint(
            "command_type IN ('bulk_assignment', 'team_escalation', "
            "'intervention_outreach', 'cohort_review')",
            name="ck_action_command_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'in_flight', 'completed', 'partial', "
            "'failed', 'unknown_reconciliation', 'cancelled')",
            name="ck_action_command_status",
        ),
        sa.CheckConstraint(
            "proposal_revision > 0",
            name="ck_action_command_proposal_revision_positive",
        ),
    )

    op.create_table(
        "action_command_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("command_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("enrollment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expected_case_revision", sa.Integer(), nullable=True),
        sa.Column("target_team_id", sa.String(100), nullable=True),
        sa.Column("target_assignee_id", sa.String(100), nullable=True),
        sa.Column("follow_up_title", sa.String(200), nullable=True),
        sa.Column("follow_up_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("playbook_key", sa.String(100), nullable=True),
        sa.Column("channel", sa.String(40), nullable=True),
        sa.Column("template_version", sa.String(40), nullable=True),
        sa.Column("recipient_destination", sa.String(200), nullable=True),
        sa.Column("execution_status", sa.String(40), nullable=False),
        sa.Column("lease_owner", sa.String(120), nullable=True),
        sa.Column("leased_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("provider_idempotency_key", sa.String(200), nullable=False),
        sa.Column("provider_correlation_id", sa.String(200), nullable=True),
        sa.Column("intervention_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("failure_code", sa.String(80), nullable=True),
        sa.Column("safe_detail", postgresql.JSONB(), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciled_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciliation_note", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "command_id"],
            [
                "action_commands.institution_id",
                "action_commands.program_id",
                "action_commands.id",
            ],
            name="fk_command_target_command_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "approval_id", "enrollment_id"],
            [
                "proposal_approval_targets.institution_id",
                "proposal_approval_targets.program_id",
                "proposal_approval_targets.approval_id",
                "proposal_approval_targets.enrollment_id",
            ],
            name="fk_command_target_approved_target",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "case_id"],
            [
                "support_cases.institution_id",
                "support_cases.program_id",
                "support_cases.id",
            ],
            name="fk_command_target_case_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "target_team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_command_target_team_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "intervention_id"],
            [
                "interventions.institution_id",
                "interventions.program_id",
                "interventions.id",
            ],
            name="fk_command_target_intervention_scope",
        ),
        sa.ForeignKeyConstraint(
            ["reconciled_by"],
            ["user_identities.id"],
            name="fk_command_target_reconciler",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "command_id", "enrollment_id",
            name="uq_command_target_enrollment",
        ),
        sa.UniqueConstraint(
            "institution_id", "provider_idempotency_key",
            name="uq_command_target_provider_idempotency",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_command_target_scope_id",
        ),
        sa.CheckConstraint(
            "execution_status IN ('pending', 'in_flight', 'confirmed', 'failed', "
            "'unknown_delivery', 'rejected_stale', 'rejected_consent', "
            "'rejected_scope', 'rejected_revoked', 'cancelled')",
            name="ck_command_target_execution_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_command_target_attempt_count_nonnegative",
        ),
    )

    op.create_index(
        "ix_action_command_targets_status_created",
        "action_command_targets",
        ["institution_id", "execution_status", "created_at"],
    )

    op.create_table(
        "intervention_delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("command_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("command_target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("intervention_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("phase", sa.String(40), nullable=False),
        sa.Column("worker_lease_id", sa.String(120), nullable=True),
        sa.Column("provider_idempotency_key", sa.String(200), nullable=False),
        sa.Column("provider_correlation_id", sa.String(200), nullable=True),
        sa.Column("failure_code", sa.String(80), nullable=True),
        sa.Column("safe_detail", postgresql.JSONB(), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "command_id"],
            [
                "action_commands.institution_id",
                "action_commands.program_id",
                "action_commands.id",
            ],
            name="fk_attempt_command_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "command_target_id"],
            [
                "action_command_targets.institution_id",
                "action_command_targets.program_id",
                "action_command_targets.id",
            ],
            name="fk_attempt_target_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "intervention_id"],
            [
                "interventions.institution_id",
                "interventions.program_id",
                "interventions.id",
            ],
            name="fk_attempt_intervention_scope",
        ),
        sa.CheckConstraint(
            "attempt_number >= 0",
            name="ck_attempt_number_nonnegative",
        ),
        sa.CheckConstraint(
            "phase IN ('started', 'confirmed', 'transient_failed', "
            "'permanent_failed', 'timeout_unknown', 'rejected_pre_dispatch', "
            "'reconciled', 'cancelled')",
            name="ck_attempt_phase",
        ),
    )

    op.create_index(
        "ix_delivery_attempts_target_recorded",
        "intervention_delivery_attempts",
        ["command_target_id", "recorded_at"],
    )

    op.execute("""
        CREATE TRIGGER trg_intervention_delivery_attempts_immutable
        BEFORE UPDATE OR DELETE ON intervention_delivery_attempts
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation();
    """)


def downgrade():
    op.execute(
        "DROP TRIGGER IF EXISTS trg_intervention_delivery_attempts_immutable "
        "ON intervention_delivery_attempts"
    )
    op.drop_index(
        "ix_delivery_attempts_target_recorded",
        table_name="intervention_delivery_attempts",
    )
    op.drop_table("intervention_delivery_attempts")
    op.drop_index(
        "ix_action_command_targets_status_created",
        table_name="action_command_targets",
    )
    op.drop_table("action_command_targets")
    op.drop_table("action_commands")
    op.drop_table("learner_consents")
    op.drop_constraint("ck_intervention_delivery_status", "interventions", type_="check")
    op.create_check_constraint(
        "ck_intervention_delivery_status",
        "interventions",
        "delivery_status IN ('pending', 'queued', 'sent', 'delivered', 'failed', 'cancelled')",
    )
    op.drop_constraint("ck_intervention_consent_status", "interventions", type_="check")
    op.create_check_constraint(
        "ck_intervention_consent_status",
        "interventions",
        "consent_status IN ('granted', 'not_required', 'denied', 'pending')",
    )

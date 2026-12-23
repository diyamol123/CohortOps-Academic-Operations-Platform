"""Add P5 outcome windows, IdP group mappings, retention policies, and readiness."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f1b8c3d7e200"
down_revision = "08a4c2d9e100"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint(
        "ck_agent_run_capability_subject", "agent_runs", type_="check"
    )
    op.create_check_constraint(
        "ck_agent_run_capability_subject",
        "agent_runs",
        """
        (capability = 'cohort_investigation'
            AND cohort_id IS NOT NULL AND case_id IS NULL)
        OR
        (capability = 'learner_case_preparation'
            AND case_id IS NOT NULL AND cohort_id IS NULL)
        OR
        (capability = 'outcome_review'
            AND case_id IS NULL)
        """,
    )

    op.drop_index("uq_agent_run_cohort_configured", table_name="agent_runs")
    op.drop_index("uq_agent_run_cohort_unconfigured", table_name="agent_runs")
    op.create_index(
        "uq_agent_run_cohort_configured",
        "agent_runs",
        [
            "institution_id",
            "program_id",
            "capability",
            "cohort_id",
            "trigger_revision",
            "configuration_id",
            "configuration_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "capability = 'cohort_investigation' "
            "AND cohort_id IS NOT NULL AND configuration_id IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_cohort_unconfigured",
        "agent_runs",
        [
            "institution_id",
            "program_id",
            "capability",
            "cohort_id",
            "trigger_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "capability = 'cohort_investigation' "
            "AND cohort_id IS NOT NULL AND configuration_id IS NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_outcome_configured",
        "agent_runs",
        [
            "institution_id",
            "program_id",
            "capability",
            "trigger_reference",
            "trigger_revision",
            "configuration_id",
            "configuration_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "capability = 'outcome_review' AND configuration_id IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_outcome_unconfigured",
        "agent_runs",
        [
            "institution_id",
            "program_id",
            "capability",
            "trigger_reference",
            "trigger_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "capability = 'outcome_review' AND configuration_id IS NULL"
        ),
    )

    op.create_table(
        "outcome_windows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cohort_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column(
            "qualifying_activity_definition", postgresql.JSONB(), nullable=False
        ),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_outcome_window_program_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_outcome_window_cohort_scope",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_outcome_window_creator",
        ),
        sa.ForeignKeyConstraint(
            ["closed_by"],
            ["user_identities.id"],
            name="fk_outcome_window_closer",
        ),
        sa.UniqueConstraint(
            "institution_id", "program_id", "id",
            name="uq_outcome_window_scope_id",
        ),
        sa.CheckConstraint(
            "window_end >= window_start", name="ck_outcome_window_bounds"
        ),
        sa.CheckConstraint(
            "status IN ('open', 'closed', 'reviewed')",
            name="ck_outcome_window_status",
        ),
        sa.CheckConstraint(
            "revision > 0", name="ck_outcome_window_revision_positive"
        ),
        sa.CheckConstraint(
            "length(trim(title)) > 0", name="ck_outcome_window_title_nonempty"
        ),
    )
    op.create_index(
        "ix_outcome_windows_scope_status",
        "outcome_windows",
        ["institution_id", "program_id", "status", "window_end"],
    )

    op.create_table(
        "idp_group_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("issuer", sa.String(500), nullable=False),
        sa.Column("group_name", sa.String(200), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("cohort_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("team_id", sa.String(100), nullable=True),
        sa.Column("role", sa.String(60), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("previewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("previewed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
            name="fk_idp_group_mapping_institution",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id"],
            ["programs.institution_id", "programs.id"],
            name="fk_idp_group_mapping_program_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "cohort_id"],
            ["cohorts.institution_id", "cohorts.program_id", "cohorts.id"],
            name="fk_idp_group_mapping_cohort_scope",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "program_id", "team_id"],
            ["teams.institution_id", "teams.program_id", "teams.id"],
            name="fk_idp_group_mapping_team_scope",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_creator",
        ),
        sa.ForeignKeyConstraint(
            ["previewed_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_previewer",
        ),
        sa.ForeignKeyConstraint(
            ["published_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_publisher",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_revoker",
        ),
        sa.UniqueConstraint(
            "institution_id", "id",
            name="uq_idp_group_mapping_institution_id",
        ),
        sa.CheckConstraint(
            "team_id IS NULL OR program_id IS NOT NULL",
            name="ck_idp_group_mapping_team_requires_program",
        ),
        sa.CheckConstraint(
            "cohort_id IS NULL OR program_id IS NOT NULL",
            name="ck_idp_group_mapping_cohort_requires_program",
        ),
        sa.CheckConstraint(
            "role IN ('counselor', 'program_owner', 'auditor', 'technical_operator')",
            name="ck_idp_group_mapping_role",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'revoked')",
            name="ck_idp_group_mapping_status",
        ),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_idp_group_mapping_revision_positive",
        ),
        sa.CheckConstraint(
            "length(trim(issuer)) > 0 AND length(trim(group_name)) > 0",
            name="ck_idp_group_mapping_nonempty",
        ),
    )
    op.create_index(
        "uq_active_published_idp_group_mapping",
        "idp_group_mappings",
        [
            "institution_id",
            "issuer",
            "group_name",
            sa.text("COALESCE(program_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            sa.text("COALESCE(cohort_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            sa.text("COALESCE(team_id, '')"),
            "role",
        ],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_index(
        "ix_idp_group_mapping_lookup",
        "idp_group_mappings",
        ["institution_id", "issuer", "group_name", "status"],
    )

    op.create_table(
        "idp_group_mapping_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("mapping_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=True),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id", "mapping_id"],
            ["idp_group_mappings.institution_id", "idp_group_mappings.id"],
            name="fk_idp_group_mapping_event_parent",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["user_identities.id"],
            name="fk_idp_group_mapping_event_actor",
        ),
        sa.UniqueConstraint(
            "institution_id", "mapping_id", "revision",
            name="uq_idp_group_mapping_event_revision",
        ),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_idp_group_mapping_event_revision_positive",
        ),
        sa.CheckConstraint(
            "action IN ('draft_created', 'previewed', 'published', 'revoked')",
            name="ck_idp_group_mapping_event_action",
        ),
    )
    op.create_index(
        "ix_idp_group_mapping_events_time",
        "idp_group_mapping_events",
        ["institution_id", "mapping_id", "occurred_at"],
    )
    op.execute("""
        CREATE TRIGGER trg_idp_group_mapping_events_immutable
        BEFORE UPDATE OR DELETE ON idp_group_mapping_events
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation();
    """)

    op.create_table(
        "retention_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_key", sa.String(80), nullable=False),
        sa.Column(
            "ephemeral_idempotency_days", sa.Integer(), nullable=False
        ),
        sa.Column(
            "audit_ledger_retention_days", sa.Integer(), nullable=False
        ),
        sa.Column(
            "targets_customer_approved", sa.Boolean(), nullable=False
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
            name="fk_retention_policy_institution",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["user_identities.id"],
            name="fk_retention_policy_actor",
        ),
        sa.UniqueConstraint(
            "institution_id", "policy_key",
            name="uq_retention_policy_institution_key",
        ),
        sa.CheckConstraint(
            "ephemeral_idempotency_days >= 1",
            name="ck_retention_policy_ephemeral_days",
        ),
        sa.CheckConstraint(
            "audit_ledger_retention_days >= 365",
            name="ck_retention_policy_audit_days",
        ),
        sa.CheckConstraint(
            "revision > 0",
            name="ck_retention_policy_revision_positive",
        ),
    )

    op.create_table(
        "operational_readiness_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("institution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("record_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column(
            "targets_customer_approved", sa.Boolean(), nullable=False
        ),
        sa.Column("provisional_targets", postgresql.JSONB(), nullable=False),
        sa.Column("measured_metrics", postgresql.JSONB(), nullable=False),
        sa.Column("evidence_reference", sa.String(500), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
        sa.Column("recorded_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
            name="fk_readiness_record_institution",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"],
            ["user_identities.id"],
            name="fk_readiness_record_actor",
        ),
        sa.CheckConstraint(
            "record_type IN ('load_benchmark', 'restore_drill', "
            "'retention_run', 'rollout_disposition')",
            name="ck_readiness_record_type",
        ),
        sa.CheckConstraint(
            "status IN ('passed', 'failed', 'open', 'conditional', 'approved')",
            name="ck_readiness_record_status",
        ),
    )
    op.create_index(
        "ix_operational_readiness_inst_time",
        "operational_readiness_records",
        ["institution_id", "record_type", "recorded_at"],
    )
    op.execute("""
        CREATE TRIGGER trg_operational_readiness_immutable
        BEFORE UPDATE OR DELETE ON operational_readiness_records
        FOR EACH ROW
        EXECUTE FUNCTION prevent_immutable_record_mutation();
    """)


def downgrade():
    conn = op.get_bind()
    existing_outcome_reviews = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM agent_runs WHERE capability = 'outcome_review'"
        )
    ).scalar_one()
    if existing_outcome_reviews > 0:
        raise RuntimeError(
            "Cannot safely downgrade P5 migration f1b8c3d7e200: "
            f"{existing_outcome_reviews} historical agent_runs row(s) with "
            "capability='outcome_review' exist. Preserve or archive historical "
            "P5 AgentRun records explicitly before downgrading."
        )

    op.execute(
        "DROP TRIGGER IF EXISTS trg_operational_readiness_immutable "
        "ON operational_readiness_records"
    )
    op.drop_index(
        "ix_operational_readiness_inst_time",
        table_name="operational_readiness_records",
    )
    op.drop_table("operational_readiness_records")
    op.drop_table("retention_policies")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_idp_group_mapping_events_immutable "
        "ON idp_group_mapping_events"
    )
    op.drop_index(
        "ix_idp_group_mapping_events_time",
        table_name="idp_group_mapping_events",
    )
    op.drop_table("idp_group_mapping_events")
    op.drop_index(
        "ix_idp_group_mapping_lookup", table_name="idp_group_mappings"
    )
    op.drop_index(
        "uq_active_published_idp_group_mapping", table_name="idp_group_mappings"
    )
    op.drop_table("idp_group_mappings")
    op.drop_index(
        "ix_outcome_windows_scope_status", table_name="outcome_windows"
    )
    op.drop_table("outcome_windows")

    op.drop_index("uq_agent_run_outcome_unconfigured", table_name="agent_runs")
    op.drop_index("uq_agent_run_outcome_configured", table_name="agent_runs")
    op.drop_index("uq_agent_run_cohort_unconfigured", table_name="agent_runs")
    op.drop_index("uq_agent_run_cohort_configured", table_name="agent_runs")
    op.create_index(
        "uq_agent_run_cohort_configured",
        "agent_runs",
        [
            "institution_id",
            "program_id",
            "capability",
            "cohort_id",
            "trigger_revision",
            "configuration_id",
            "configuration_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "cohort_id IS NOT NULL AND configuration_id IS NOT NULL"
        ),
    )
    op.create_index(
        "uq_agent_run_cohort_unconfigured",
        "agent_runs",
        [
            "institution_id",
            "program_id",
            "capability",
            "cohort_id",
            "trigger_revision",
        ],
        unique=True,
        postgresql_where=sa.text(
            "cohort_id IS NOT NULL AND configuration_id IS NULL"
        ),
    )
    op.drop_constraint(
        "ck_agent_run_capability_subject", "agent_runs", type_="check"
    )
    op.create_check_constraint(
        "ck_agent_run_capability_subject",
        "agent_runs",
        """
        (capability = 'cohort_investigation'
            AND cohort_id IS NOT NULL AND case_id IS NULL)
        OR
        (capability = 'learner_case_preparation'
            AND case_id IS NOT NULL AND cohort_id IS NULL)
        """,
    )

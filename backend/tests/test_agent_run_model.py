"""Offline schema tests for durable, scope-bound P3 agent runs."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index

from backend.app.models.agent_run import AgentRun


def test_agent_run_table_has_required_columns():
    columns = AgentRun.__table__.columns

    required = {
        "id",
        "institution_id",
        "program_id",
        "capability",
        "cohort_id",
        "case_id",
        "trigger_revision",
        "trigger_reference",
        "configuration_id",
        "configuration_revision",
        "configuration_hash",
        "status",
        "failure_code",
        "queued_at",
        "started_at",
        "finished_at",
    }

    assert required.issubset(set(columns.keys()))


def test_agent_run_has_scope_and_subject_foreign_keys():
    foreign_keys = [
        constraint
        for constraint in AgentRun.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    ]

    targets = {
        element.target_fullname
        for constraint in foreign_keys
        for element in constraint.elements
    }

    assert "programs.institution_id" in targets
    assert "programs.id" in targets
    assert "cohorts.institution_id" in targets
    assert "cohorts.program_id" in targets
    assert "cohorts.id" in targets
    assert "support_cases.institution_id" in targets
    assert "support_cases.program_id" in targets
    assert "support_cases.id" in targets
    assert "configuration_revisions.revision" in targets


def test_agent_run_has_capability_subject_check():
    checks = [
        str(constraint.sqltext)
        for constraint in AgentRun.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    combined = " ".join(checks)

    assert "cohort_investigation" in combined
    assert "learner_case_preparation" in combined
    assert "cohort_id IS NOT NULL" in combined
    assert "case_id IS NOT NULL" in combined


def test_agent_run_checks_revision_configuration_and_status():
    checks = [
        str(constraint.sqltext)
        for constraint in AgentRun.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    combined = " ".join(checks)

    assert "trigger_revision > 0" in combined
    assert "length(trigger_reference) > 0" in combined
    assert "configuration_revision > 0" in combined
    assert "length(configuration_hash) = 64" in combined
    assert "queued" in combined
    assert "running" in combined
    assert "validated" in combined
    assert "fallback" in combined
    assert "failed" in combined


def test_agent_run_has_database_level_deduplication_indexes():
    indexes = {
        index.name: index
        for index in AgentRun.__table__.indexes
        if isinstance(index, Index)
    }

    expected = {
        "uq_agent_run_cohort_configured",
        "uq_agent_run_cohort_unconfigured",
        "uq_agent_run_case_configured",
        "uq_agent_run_case_unconfigured",
        "ix_agent_run_scope_status",
    }

    assert expected.issubset(set(indexes.keys()))

    for name in expected - {"ix_agent_run_scope_status"}:
        assert indexes[name].unique is True
        assert indexes[name].dialect_options["postgresql"]["where"] is not None


def test_agent_run_defaults_to_queued_status():
    assert AgentRun.status.default.arg == "queued"
    assert AgentRun.queued_at.default is not None

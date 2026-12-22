"""Targeted validation tests for P3 read-tool category and budget enforcement."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.c02_controls import WorkloadQuotaPolicy, WorkloadQuotaUsage
from backend.app.models.cases import CaseEvent
from backend.app.models.findings import Finding, FindingRevision
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
from backend.app.models.signals import Signal
from backend.app.services.agent_run_service import enqueue_agent_run
from backend.app.services.case_service import apply_case_action, create_support_case
from backend.app.services.configuration_service import (
    approve_model_provider,
    create_configuration,
    publish_configuration,
    test_configuration as run_configuration_test,
)
from backend.app.services.scope_service import resolve_effective_access
from backend.app.workers import p3_agent_run_worker as worker
from backend.app.workers.p3_read_tools import execute_authorized_read_tools


def _seed_scope_and_published_profile(
    monkeypatch,
    *,
    capability: str,
    data_categories: list[str],
    max_tool_calls: int = 2,
    with_finding: bool = False,
):
    """Create isolated PostgreSQL entities and one approved published model profile."""
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    signal_id = uuid4()
    admin_id = uuid4()
    learner_id = uuid4()
    enrollment_id = uuid4()
    secret_name = f"p3-tool-guard-{uuid4().hex[:8]}"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_{secret_name.upper().replace('-', '_')}",
        "mock-tool-guard-credential",
    )

    workload_key = (
        "p3_cohort_investigation"
        if capability == "cohort_investigation"
        else "p3_learner_case_preparation"
    )

    with factory.begin() as session:
        session.add(Institution(
            id=institution_id,
            name="P3 Tool Guard Test Institution",
            code=f"P3TG-{uuid4().hex[:8]}",
        ))
        session.flush()
        session.add(Program(
            id=program_id,
            institution_id=institution_id,
            name="P3 Tool Guard Program",
            code=f"P3TGP-{uuid4().hex[:6]}",
        ))
        session.flush()
        session.add(Cohort(
            id=cohort_id,
            institution_id=institution_id,
            program_id=program_id,
            name="P3 Tool Guard Cohort",
            academic_year="2026-2027",
            code=f"P3TGC-{uuid4().hex[:6]}",
            revision=1,
        ))
        session.add(UserIdentity(
            id=admin_id,
            issuer="https://p3-tool-guard.example",
            subject=f"p3-tg-{admin_id}",
        ))
        session.add(Learner(id=learner_id, institution_id=institution_id))
        session.flush()

        session.add(AccessGrant(
            institution_id=institution_id,
            user_id=admin_id,
            program_id=program_id,
            team_id=None,
            role="configuration_administrator",
            status="active",
            revision=1,
        ))
        session.add(Signal(
            id=signal_id,
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=None,
            cohort_id=cohort_id,
            concern="Cohort tool boundary test signal",
            measured_at=datetime.now(timezone.utc),
            coverage_status="complete",
            evidence_references=[{"source": "synthetic-tool-guard-test"}],
            policy_revision=1,
            source_watermark="p3-tool-guard",
        ))
        session.add(Enrollment(
            id=enrollment_id,
            institution_id=institution_id,
            learner_id=learner_id,
            program_id=program_id,
            cohort_id=cohort_id,
            start_at=datetime.now(timezone.utc),
        ))
        session.add(WorkloadQuotaPolicy(
            institution_id=institution_id,
            workload_key=workload_key,
            max_units=5,
            window_seconds=3600,
            enabled=True,
            revision=1,
        ))
        session.flush()

        if with_finding:
            finding = Finding(
                institution_id=institution_id,
                program_id=program_id,
            )
            session.add(finding)
            session.flush()
            session.add(FindingRevision(
                institution_id=institution_id,
                program_id=program_id,
                finding_id=finding.id,
                revision=1,
                scope_type="cohort",
                cohort_id=cohort_id,
                triggering_signal_id=signal_id,
                snapshot_at=datetime.now(timezone.utc),
                evidence_links=[],
            ))

        case_id = None
        case_revision = None
        assign_event_id = None
        if capability == "learner_case_preparation":
            case = create_support_case(
                session,
                institution_id=institution_id,
                program_id=program_id,
                enrollment_id=enrollment_id,
                concern="Case tool boundary check",
            )
            case = apply_case_action(
                session,
                case_id=case.id,
                institution_id=institution_id,
                program_id=program_id,
                expected_revision=1,
                action="assign",
                assignee_id="counselor-1",
            )
            assign_event = session.scalar(
                select(CaseEvent).where(
                    CaseEvent.case_id == case.id,
                    CaseEvent.event_type == "assign",
                )
            )
            case_id = case.id
            case_revision = case.revision
            assign_event_id = assign_event.id
            # Remove unused deferred outbox row so shared-DB test suites stay clean.
            session.execute(
                delete(P3TriggerOutbox).where(
                    P3TriggerOutbox.institution_id == institution_id
                )
            )

        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        config, rev = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="model",
            content={
                "provider": "gemini",
                "deployment": "gemini-test-model",
                "enabled": True,
                "allowed_capabilities": [capability],
                "program_scope": str(program_id),
                "data_categories": data_categories,
                "timeout_seconds": 15,
                "max_tool_calls": max_tool_calls,
                "max_context_items": 10,
            },
            credential_binding=f"secret-ref:{institution_id}:{secret_name}",
        )
        config_id = config.id
        revision_num = rev.revision

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=revision_num,
        )
        approve_model_provider(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=revision_num,
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=revision_num,
        )

    return {
        "factory": factory,
        "institution_id": institution_id,
        "program_id": program_id,
        "cohort_id": cohort_id,
        "signal_id": signal_id,
        "case_id": case_id,
        "case_revision": case_revision,
        "assign_event_id": assign_event_id,
        "configuration_id": config_id,
    }


def test_cohort_investigation_rejects_disallowed_cohort_metrics(monkeypatch):
    setup = _seed_scope_and_published_profile(
        monkeypatch,
        capability="cohort_investigation",
        data_categories=["cohort_membership"],
    )
    factory = setup["factory"]
    provider_calls = []

    def unexpected_provider(**kwargs):
        provider_calls.append(kwargs)
        raise AssertionError("Provider must not execute when cohort_metrics is excluded.")

    monkeypatch.setattr(worker, "generate_p3_explanation", unexpected_provider)

    with factory.begin() as session:
        run = enqueue_agent_run(
            session,
            institution_id=setup["institution_id"],
            program_id=setup["program_id"],
            capability="cohort_investigation",
            subject_id=setup["cohort_id"],
            expected_revision=1,
            trigger_reference=str(setup["signal_id"]),
            configuration_id=setup["configuration_id"],
        )
        run_id = run.id

    assert worker.execute_agent_run(run_id, factory) == "fallback"

    with factory() as session:
        saved = session.get(AgentRun, run_id)
        result = session.scalar(
            select(AgentRunResult).where(AgentRunResult.agent_run_id == run_id)
        )
        usage = session.scalar(
            select(WorkloadQuotaUsage).where(
                WorkloadQuotaUsage.institution_id == setup["institution_id"]
            )
        )
        assert saved.status == "fallback"
        assert saved.failure_code == "cohort_metrics_not_allowed"
        assert result is None
        assert usage is None
        assert provider_calls == []


def test_learner_case_preparation_rejects_disallowed_case_history(monkeypatch):
    setup = _seed_scope_and_published_profile(
        monkeypatch,
        capability="learner_case_preparation",
        data_categories=["activity_timeline"],
    )
    factory = setup["factory"]
    provider_calls = []

    def unexpected_provider(**kwargs):
        provider_calls.append(kwargs)
        raise AssertionError("Provider must not execute when case_history is excluded.")

    monkeypatch.setattr(worker, "generate_p3_explanation", unexpected_provider)

    with factory.begin() as session:
        run = enqueue_agent_run(
            session,
            institution_id=setup["institution_id"],
            program_id=setup["program_id"],
            capability="learner_case_preparation",
            subject_id=setup["case_id"],
            expected_revision=setup["case_revision"],
            trigger_reference=str(setup["assign_event_id"]),
            configuration_id=setup["configuration_id"],
        )
        run_id = run.id

    assert worker.execute_agent_run(run_id, factory) == "fallback"

    with factory() as session:
        saved = session.get(AgentRun, run_id)
        result = session.scalar(
            select(AgentRunResult).where(AgentRunResult.agent_run_id == run_id)
        )
        usage = session.scalar(
            select(WorkloadQuotaUsage).where(
                WorkloadQuotaUsage.institution_id == setup["institution_id"]
            )
        )
        assert saved.status == "fallback"
        assert saved.failure_code == "case_history_not_allowed"
        assert result is None
        assert usage is None
        assert provider_calls == []


def test_execute_authorized_read_tools_rejects_exhausted_budget(monkeypatch):
    cohort_setup = _seed_scope_and_published_profile(
        monkeypatch,
        capability="cohort_investigation",
        data_categories=["cohort_metrics"],
    )
    case_setup = _seed_scope_and_published_profile(
        monkeypatch,
        capability="learner_case_preparation",
        data_categories=["case_history"],
    )

    with cohort_setup["factory"].begin() as session:
        cohort_run = enqueue_agent_run(
            session,
            institution_id=cohort_setup["institution_id"],
            program_id=cohort_setup["program_id"],
            capability="cohort_investigation",
            subject_id=cohort_setup["cohort_id"],
            expected_revision=1,
            trigger_reference=str(cohort_setup["signal_id"]),
            configuration_id=cohort_setup["configuration_id"],
        )
        cohort_run_id = cohort_run.id

    with case_setup["factory"].begin() as session:
        case_run = enqueue_agent_run(
            session,
            institution_id=case_setup["institution_id"],
            program_id=case_setup["program_id"],
            capability="learner_case_preparation",
            subject_id=case_setup["case_id"],
            expected_revision=case_setup["case_revision"],
            trigger_reference=str(case_setup["assign_event_id"]),
            configuration_id=case_setup["configuration_id"],
        )
        case_run_id = case_run.id

    with cohort_setup["factory"]() as session:
        cohort_run = session.get(AgentRun, cohort_run_id)
        with pytest.raises(ValueError, match="tool_call_budget_exhausted"):
            execute_authorized_read_tools(
                session,
                cohort_run,
                categories={"cohort_metrics"},
                max_tool_calls=0,
                max_context_items=10,
            )

    with case_setup["factory"]() as session:
        case_run = session.get(AgentRun, case_run_id)
        with pytest.raises(ValueError, match="tool_call_budget_exhausted"):
            execute_authorized_read_tools(
                session,
                case_run,
                categories={"case_history"},
                max_tool_calls=0,
                max_context_items=10,
            )


def test_worker_tool_budget_skips_secondary_read_tools_at_max_tool_calls(monkeypatch):
    setup = _seed_scope_and_published_profile(
        monkeypatch,
        capability="cohort_investigation",
        data_categories=["cohort_metrics", "cohort_membership"],
        max_tool_calls=1,
        with_finding=True,
    )
    factory = setup["factory"]
    captured_facts = {}

    def fake_provider(**kwargs):
        captured_facts.update(kwargs["facts"])
        return {
            "summary": "Primary cohort metrics read completed within budget.",
            "reasons": ["Secondary tool call stayed within max_tool_calls=1."],
            "confidence_note": "Membership summary skipped at budget limit.",
            "citations": [
                {
                    "source_type": "cohort",
                    "source_id": str(setup["cohort_id"]),
                    "revision": 1,
                }
            ],
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", fake_provider)

    with factory.begin() as session:
        run = enqueue_agent_run(
            session,
            institution_id=setup["institution_id"],
            program_id=setup["program_id"],
            capability="cohort_investigation",
            subject_id=setup["cohort_id"],
            expected_revision=1,
            trigger_reference=str(setup["signal_id"]),
            configuration_id=setup["configuration_id"],
        )
        run_id = run.id

    assert worker.execute_agent_run(run_id, factory) == "validated"
    assert captured_facts["tool_trace"] == [
        {"tool": "read_cohort_metrics", "category": "cohort_metrics", "records": 3},
        {
            "tool": "read_cohort_membership_summary",
            "category": "cohort_membership",
            "skipped": "max_tool_calls_reached",
        },
    ]

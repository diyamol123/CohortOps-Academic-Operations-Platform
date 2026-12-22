"""Offline validation tests for P3 agent-run enqueueing."""

from uuid import uuid4

import pytest

from backend.app.services.agent_run_service import (
    enqueue_agent_run,
    AgentRunRevisionConflict,
    AgentRunSubjectNotFound,
    AgentRunTriggerConflict,
)


class NoDatabaseSession:
    """Fail if input validation unexpectedly reaches the database."""

    def in_transaction(self):
        return False

    def begin(self):
        raise AssertionError("Database must not be reached for invalid input.")


def valid_arguments():
    return {
        "institution_id": uuid4(),
        "program_id": uuid4(),
        "capability": "cohort_investigation",
        "subject_id": uuid4(),
        "expected_revision": 1,
        "trigger_reference": str(uuid4()),
    }


def test_rejects_unsupported_capability():
    args = valid_arguments()
    args["capability"] = "outreach_generation"

    with pytest.raises(ValueError, match="Unsupported"):
        enqueue_agent_run(NoDatabaseSession(), **args)


@pytest.mark.parametrize("field", ["institution_id", "program_id", "subject_id"])
def test_rejects_invalid_scope_uuids(field):
    args = valid_arguments()
    args[field] = "not-a-uuid"

    with pytest.raises(ValueError, match="valid UUID"):
        enqueue_agent_run(NoDatabaseSession(), **args)


@pytest.mark.parametrize("revision", [0, -1, True, "1"])
def test_rejects_invalid_revisions(revision):
    args = valid_arguments()
    args["expected_revision"] = revision

    with pytest.raises(ValueError, match="positive integer"):
        enqueue_agent_run(NoDatabaseSession(), **args)


@pytest.mark.parametrize("trigger", ["", "   ", "x" * 201])
def test_rejects_invalid_trigger_reference(trigger):
    args = valid_arguments()
    args["trigger_reference"] = trigger

    with pytest.raises(ValueError, match="trigger_reference"):
        enqueue_agent_run(NoDatabaseSession(), **args)


def test_rejects_invalid_cohort_signal_uuid():
    args = valid_arguments()
    args["trigger_reference"] = "not-a-signal-uuid"

    with pytest.raises(AgentRunSubjectNotFound, match="signal ID"):
        enqueue_agent_run(NoDatabaseSession(), **args)


def test_rejects_non_uuid_case_trigger_reference_before_database():
    args = valid_arguments()
    args["capability"] = "learner_case_preparation"
    args["trigger_reference"] = "case-event-123"

    with pytest.raises(AgentRunSubjectNotFound, match="case event ID"):
        enqueue_agent_run(NoDatabaseSession(), **args)


def test_valid_uuid_case_trigger_reaches_scoped_database_validation():
    args = valid_arguments()
    args["capability"] = "learner_case_preparation"
    args["trigger_reference"] = str(uuid4())

    with pytest.raises(AssertionError, match="Database"):
        enqueue_agent_run(NoDatabaseSession(), **args)


# PostgreSQL integration tests for durable P3 enqueueing.

from datetime import datetime, timezone

from sqlalchemy import delete, select

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.models.agent_run import AgentRun
from backend.app.models.signals import Signal
from backend.app.models.agent_run_quota import AgentRunQuotaReservation
from backend.app.models.c02_controls import WorkloadQuotaPolicy, WorkloadQuotaUsage
from backend.app.services.c02_control_service import (
    reserve_agent_run_quota,
    consume_agent_run_quota,
    release_agent_run_quota,
)


@pytest.fixture
def agent_run_database_context():
    factory = get_session_factory()

    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    signal_id = uuid4()

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="P3 Agent Run Test Institution",
                code=f"P3-{uuid4().hex[:10]}",
            )
        )
        session.flush()

        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="P3 Agent Run Test Program",
                code=f"P3P-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            Cohort(
                id=cohort_id,
                institution_id=institution_id,
                program_id=program_id,
                name="P3 Test Cohort",
                academic_year="2026-2027",
                code=f"P3C-{uuid4().hex[:8]}",
                revision=1,
            )
        )
        session.flush()

        session.add(
            Signal(
                id=signal_id,
                institution_id=institution_id,
                program_id=program_id,
                enrollment_id=None,
                cohort_id=cohort_id,
                concern="P3 integration test signal",
                measured_at=datetime.now(timezone.utc),
                coverage_status="complete",
                evidence_references=[{"source": "synthetic-test"}],
                policy_revision=1,
                source_watermark="p3-test",
            )
        )

    context = {
        "factory": factory,
        "institution_id": institution_id,
        "program_id": program_id,
        "cohort_id": cohort_id,
        "signal_id": signal_id,
    }

    yield context

    # Preserve test records: AgentRun and AgentRunResult are audit-linked,
    # and their referenced cohort/configuration records must remain intact.

def test_unconfigured_cohort_run_is_persisted_as_fallback(
    agent_run_database_context,
):
    context = agent_run_database_context

    arguments = {
        "institution_id": context["institution_id"],
        "program_id": context["program_id"],
        "capability": "cohort_investigation",
        "subject_id": context["cohort_id"],
        "expected_revision": 1,
        "trigger_reference": str(context["signal_id"]),
    }

    with context["factory"]() as session:
        first = enqueue_agent_run(session, **arguments)
        session.commit()

        first_id = first.id

        assert first.status == "fallback"
        assert first.failure_code == "model_profile_unavailable"
        assert first.configuration_id is None
        assert first.configuration_revision is None
        assert first.configuration_hash is None

    with context["factory"]() as session:
        second = enqueue_agent_run(session, **arguments)
        session.commit()

        assert second.id == first_id
        assert second.status == "fallback"

    with context["factory"]() as session:
        stored_runs = session.query(AgentRun).filter_by(
            institution_id=context["institution_id"],
            cohort_id=context["cohort_id"],
        ).all()

        assert len(stored_runs) == 1
        assert stored_runs[0].failure_code == "model_profile_unavailable"


def test_different_trigger_cannot_reuse_existing_durable_run(
    agent_run_database_context,
):
    context = agent_run_database_context
    arguments = {
        "institution_id": context["institution_id"],
        "program_id": context["program_id"],
        "capability": "cohort_investigation",
        "subject_id": context["cohort_id"],
        "expected_revision": 1,
        "trigger_reference": str(context["signal_id"]),
    }

    with context["factory"]() as session:
        first = enqueue_agent_run(session, **arguments)
        session.commit()
        first_id = first.id

    second_signal_id = uuid4()
    with context["factory"].begin() as session:
        session.add(
            Signal(
                id=second_signal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                enrollment_id=None,
                cohort_id=context["cohort_id"],
                concern="Second synthetic trigger",
                measured_at=datetime.now(timezone.utc),
                coverage_status="complete",
                evidence_references=[{"source": "synthetic-test-2"}],
                policy_revision=1,
                source_watermark="p3-test-2",
            )
        )

    arguments["trigger_reference"] = str(second_signal_id)

    with context["factory"]() as session:
        with pytest.raises(AgentRunTriggerConflict, match="different trigger"):
            enqueue_agent_run(session, **arguments)
        session.rollback()

    with context["factory"]() as session:
        stored_runs = session.query(AgentRun).filter_by(
            institution_id=context["institution_id"],
            cohort_id=context["cohort_id"],
        ).all()

        assert len(stored_runs) == 1
        assert stored_runs[0].id == first_id


def _create_quota_test_run(context, max_units=2):
    """Create a real queued/fallback AgentRun and its institution quota policy."""
    with context["factory"].begin() as session:
        session.add(
            WorkloadQuotaPolicy(
                institution_id=context["institution_id"],
                workload_key="p3_cohort_investigation",
                max_units=max_units,
                window_seconds=3600,
                enabled=True,
                revision=1,
            )
        )
        run = enqueue_agent_run(
            session,
            institution_id=context["institution_id"],
            program_id=context["program_id"],
            capability="cohort_investigation",
            subject_id=context["cohort_id"],
            expected_revision=1,
            trigger_reference=str(context["signal_id"]),
        )
        run_id = run.id
    return run_id


def test_agent_run_quota_reservation_and_consumption_are_idempotent(
    agent_run_database_context,
):
    context = agent_run_database_context
    run_id = _create_quota_test_run(context, max_units=2)

    with context["factory"]() as session:
        first = reserve_agent_run_quota(
            session,
            institution_id=context["institution_id"],
            agent_run_id=run_id,
            workload_key="p3_cohort_investigation",
            units=1,
        )
        second = reserve_agent_run_quota(
            session,
            institution_id=context["institution_id"],
            agent_run_id=run_id,
            workload_key="p3_cohort_investigation",
            units=1,
        )
        assert first.id == second.id
        assert first.status == "reserved"
        session.commit()

    with context["factory"]() as session:
        usage = session.query(WorkloadQuotaUsage).filter_by(
            institution_id=context["institution_id"]
        ).one()
        assert usage.reserved_units == 1
        assert usage.used_units == 0

        first = consume_agent_run_quota(session, agent_run_id=run_id)
        second = consume_agent_run_quota(session, agent_run_id=run_id)
        assert first.id == second.id
        assert first.status == "consumed"
        session.commit()

    with context["factory"]() as session:
        usage = session.query(WorkloadQuotaUsage).filter_by(
            institution_id=context["institution_id"]
        ).one()
        assert usage.reserved_units == 0
        assert usage.used_units == 1


def test_agent_run_quota_release_and_limit_enforcement(
    agent_run_database_context,
):
    context = agent_run_database_context
    run_id = _create_quota_test_run(context, max_units=1)

    with context["factory"]() as session:
        reservation = reserve_agent_run_quota(
            session,
            institution_id=context["institution_id"],
            agent_run_id=run_id,
            workload_key="p3_cohort_investigation",
        )
        assert reservation.status == "reserved"

        released = release_agent_run_quota(session, agent_run_id=run_id)
        again = release_agent_run_quota(session, agent_run_id=run_id)
        assert released.id == again.id
        assert again.status == "released"

        with pytest.raises(ValueError, match="Released quota"):
            consume_agent_run_quota(session, agent_run_id=run_id)
        session.commit()

    with context["factory"]() as session:
        usage = session.query(WorkloadQuotaUsage).filter_by(
            institution_id=context["institution_id"]
        ).one()
        assert usage.reserved_units == 0
        assert usage.used_units == 0

        second_cohort_id = uuid4()
        session.add(
            Cohort(
                id=second_cohort_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                name="P3 Quota Test Cohort 2",
                academic_year="2026-2027",
                code=f"P3C-{uuid4().hex[:8]}",
                revision=1,
            )
        )
        session.flush()

        second_signal_id = uuid4()
        session.add(
            Signal(
                id=second_signal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                enrollment_id=None,
                cohort_id=second_cohort_id,
                concern="Quota exhaustion test signal",
                measured_at=datetime.now(timezone.utc),
                coverage_status="complete",
                evidence_references=[{"source": "quota-test"}],
                policy_revision=1,
                source_watermark="quota-test",
            )
        )
        session.flush()

        second_run = enqueue_agent_run(
            session,
            institution_id=context["institution_id"],
            program_id=context["program_id"],
            capability="cohort_investigation",
            subject_id=second_cohort_id,
            expected_revision=1,
            trigger_reference=str(second_signal_id),
        )

        with pytest.raises(ValueError, match="quota exceeded"):
            reserve_agent_run_quota(
                session,
                institution_id=context["institution_id"],
                agent_run_id=second_run.id,
                workload_key="p3_cohort_investigation",
                units=2,
            )
        session.rollback()


def test_worker_does_not_execute_unconfigured_fallback_run(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    run_id = _create_quota_test_run(context)

    def unexpected_provider_call(**kwargs):
        raise AssertionError("Fallback run must not call the provider.")

    monkeypatch.setattr(
        worker, "generate_p3_explanation", unexpected_provider_call
    )

    assert worker.execute_agent_run(
        run_id, context["factory"]
    ) == "fallback"

    with context["factory"]() as session:
        run = session.get(AgentRun, run_id)
        assert run.status == "fallback"
        assert run.failure_code == "model_profile_unavailable"


def test_worker_batch_skips_unconfigured_fallback_runs(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    run_id = _create_quota_test_run(context)

    def unexpected_provider_call(**kwargs):
        raise AssertionError("Fallback run must not call the provider.")

    monkeypatch.setattr(
        worker, "generate_p3_explanation", unexpected_provider_call
    )

    results = worker.process_queued_agent_runs(
        session_factory=context["factory"]
    )

    assert all(item[0] != str(run_id) for item in results)

    with context["factory"]() as session:
        run = session.get(AgentRun, run_id)
        assert run.status == "fallback"


# P3 configured worker integration tests.
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.provider_approval import ProviderApprovalEvent
from backend.app.models.c02_controls import WorkloadQuotaPolicy, WorkloadQuotaUsage
from backend.app.services.scope_service import resolve_effective_access
from backend.app.services.configuration_service import (
    create_configuration,
    test_configuration as run_configuration_test,
    approve_model_provider,
    revoke_model_provider,
    publish_configuration,
)


def _configured_worker_run(context, monkeypatch, *, enqueue=True):
    factory = context["factory"]
    institution_id = context["institution_id"]
    program_id = context["program_id"]
    admin_id = uuid4()
    secret_name = "p3-worker-test"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_P3_WORKER_TEST",
        "mock-worker-credential",
    )

    with factory.begin() as session:
        session.add(UserIdentity(
            id=admin_id,
            issuer="https://p3-worker-test.example",
            subject=f"p3-worker-{admin_id}",
        ))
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
        session.add(WorkloadQuotaPolicy(
            institution_id=institution_id,
            workload_key="p3_cohort_investigation",
            max_units=10,
            window_seconds=3600,
            enabled=True,
            revision=1,
        ))
        session.flush()

        access = resolve_effective_access(
            session,
            user_id=admin_id,
            institution_id=institution_id,
        )
        content = {
            "provider": "gemini",
            "deployment": "gemini-test-model",
            "enabled": True,
            "allowed_capabilities": ["cohort_investigation"],
            "program_scope": str(program_id),
            "data_categories": ["cohort_metrics"],
            "timeout_seconds": 15,
            "max_tool_calls": 1,
            "max_context_items": 10,
        }
        config, revision = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="model",
            content=content,
            credential_binding=f"secret-ref:{institution_id}:{secret_name}",
        )
        config_id = config.id
        revision_number = revision.revision

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=revision_number,
        )

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        approve_model_provider(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=revision_number,
        )

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=revision_number,
        )

    if enqueue:
        with factory.begin() as session:
            run = enqueue_agent_run(
                session,
                institution_id=institution_id,
                program_id=program_id,
                capability="cohort_investigation",
                subject_id=context["cohort_id"],
                expected_revision=1,
                trigger_reference=str(context["signal_id"]),
                configuration_id=config_id,
            )
            run_id = run.id
    else:
        run_id = None

    return {
        "run_id": run_id,
        "admin_id": admin_id,
        "configuration_id": config_id,
        "revision": revision_number,
    }


def test_dispatcher_processes_outbox_and_enqueues_once(
    agent_run_database_context, monkeypatch
):
    from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
    from backend.app.workers.p3_trigger_dispatcher import dispatch_p3_triggers

    context = agent_run_database_context
    setup = _configured_worker_run(context, monkeypatch, enqueue=False)

    with context["factory"].begin() as session:
        trigger = P3TriggerOutbox(
            institution_id=context["institution_id"],
            program_id=context["program_id"],
            cohort_id=context["cohort_id"],
            source_signal_id=context["signal_id"],
            trigger_revision=1,
            capability="cohort_investigation",
            status="deferred",
            created_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
            defer_reason="provider_approval_required",
        )
        session.add(trigger)
        session.flush()
        trigger_id = trigger.id

    with context["factory"].begin() as session:
        dispatched = dispatch_p3_triggers(session, limit=10)
        if dispatched != 1:
            current = session.get(P3TriggerOutbox, trigger_id)
            pytest.fail(
                f"Dispatcher returned {dispatched}; "
                f"trigger status={current.status}, "
                f"defer_reason={current.defer_reason}"
            )

    with context["factory"]() as session:
        trigger = session.get(P3TriggerOutbox, trigger_id)
        assert trigger.status == "processed"
        assert trigger.defer_reason is None
        assert trigger.processed_at is not None

        runs = session.execute(
            select(AgentRun).where(
                AgentRun.institution_id == context["institution_id"],
                AgentRun.program_id == context["program_id"],
                AgentRun.cohort_id == context["cohort_id"],
            )
        ).scalars().all()

        assert len(runs) == 1
        assert runs[0].status == "queued"
        assert runs[0].configuration_id == setup["configuration_id"]
        assert runs[0].trigger_reference == str(context["signal_id"])

    with context["factory"].begin() as session:
        assert dispatch_p3_triggers(session, limit=10) == 0

    with context["factory"]() as session:
        runs = session.execute(
            select(AgentRun).where(
                AgentRun.institution_id == context["institution_id"],
                AgentRun.cohort_id == context["cohort_id"],
            )
        ).scalars().all()
        assert len(runs) == 1


def _worker_result(context, run_id):
    with context["factory"]() as session:
        return (
            session.get(AgentRun, run_id),
            session.scalar(
                select(AgentRunResult).where(
                    AgentRunResult.agent_run_id == run_id
                )
            ),
            session.query(WorkloadQuotaUsage).filter_by(
                institution_id=context["institution_id"]
            ).one(),
        )


def test_configured_worker_persists_result_and_consumes_quota(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    setup = _configured_worker_run(context, monkeypatch)
    calls = []

    def fake_provider(**kwargs):
        calls.append(kwargs)
        return {
            "summary": "Evidence-based cohort explanation.",
            "reasons": ["Stored cohort signal indicates a concern."],
            "confidence_note": "Limited to supplied records.",
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", fake_provider)

    assert worker.execute_agent_run(
        setup["run_id"], context["factory"]
    ) == "validated"

    run, result, usage = _worker_result(context, setup["run_id"])
    assert run.status == "validated"
    assert result is not None
    assert result.explanation["summary"] == "Evidence-based cohort explanation."
    assert len(calls) == 1
    assert usage.used_units == 1
    assert usage.reserved_units == 0


def test_configured_worker_provider_failure_keeps_consumed_quota(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker
    from backend.app.workers.p3_provider_adapter import P3ProviderError

    context = agent_run_database_context
    setup = _configured_worker_run(context, monkeypatch)

    def failing_provider(**kwargs):
        raise P3ProviderError("provider_execution_failed")

    monkeypatch.setattr(worker, "generate_p3_explanation", failing_provider)

    assert worker.execute_agent_run(
        setup["run_id"], context["factory"]
    ) == "fallback"

    run, result, usage = _worker_result(context, setup["run_id"])
    assert run.status == "fallback"
    assert run.failure_code == "provider_execution_failed"
    assert result is None
    assert usage.used_units == 1
    assert usage.reserved_units == 0


def test_configured_worker_rechecks_revocation_before_persisting(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    setup = _configured_worker_run(context, monkeypatch)

    def revoke_during_provider(**kwargs):
        with context["factory"].begin() as session:
            access = resolve_effective_access(
                session,
                user_id=setup["admin_id"],
                institution_id=context["institution_id"],
            )
            revoke_model_provider(
                session,
                access=access,
                actor_id=setup["admin_id"],
                configuration_id=setup["configuration_id"],
                expected_revision=setup["revision"],
                reason="Worker revocation integration test.",
            )
        return {
            "summary": "This result must not be persisted.",
            "reasons": [],
            "confidence_note": "Test only.",
        }

    monkeypatch.setattr(
        worker, "generate_p3_explanation", revoke_during_provider
    )

    assert worker.execute_agent_run(
        setup["run_id"], context["factory"]
    ) == "fallback"

    run, result, usage = _worker_result(context, setup["run_id"])
    assert run.status == "fallback"
    assert run.failure_code == "provider_approval_missing_or_revoked"
    assert result is None
    assert usage.used_units == 1


def test_configured_worker_does_not_call_provider_twice(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    setup = _configured_worker_run(context, monkeypatch)
    calls = []

    def fake_provider(**kwargs):
        calls.append(kwargs)
        return {
            "summary": "One execution only.",
            "reasons": [],
            "confidence_note": "Test only.",
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", fake_provider)

    assert worker.execute_agent_run(
        setup["run_id"], context["factory"]
    ) == "validated"
    assert worker.execute_agent_run(
        setup["run_id"], context["factory"]
    ) == "validated"
    assert len(calls) == 1


def test_worker_rejects_fabricated_citation_and_out_of_scope_uuid(
    agent_run_database_context, monkeypatch
):
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    setup = _configured_worker_run(context, monkeypatch)

    fabricated_id = str(uuid4())

    def fake_provider_fabricated(**kwargs):
        return {
            "summary": "Evidence-based cohort explanation.",
            "reasons": ["Stored signal reviewed."],
            "confidence_note": "Test citation check.",
            "citations": [
                {
                    "source_type": "signal",
                    "source_id": fabricated_id,
                    "revision": 1,
                }
            ],
        }

    monkeypatch.setattr(
        worker, "generate_p3_explanation", fake_provider_fabricated
    )

    assert worker.execute_agent_run(
        setup["run_id"], context["factory"]
    ) == "fallback"

    run, result, usage = _worker_result(context, setup["run_id"])
    assert run.status == "fallback"
    assert run.failure_code == "unsupported_or_out_of_scope_citation"
    assert result is None
    assert usage.used_units == 1

    # Also ensure prose-injected out-of-scope UUIDs fail closed.
    second_cohort_id = uuid4()
    second_signal_id = uuid4()
    with context["factory"].begin() as session:
        session.add(
            Cohort(
                id=second_cohort_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                name="P3 Citation Prose Cohort",
                academic_year="2026-2027",
                code=f"P3CP-{uuid4().hex[:8]}",
                revision=1,
            )
        )
        session.flush()
        session.add(
            Signal(
                id=second_signal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                enrollment_id=None,
                cohort_id=second_cohort_id,
                concern="Prose UUID check signal",
                measured_at=datetime.now(timezone.utc),
                coverage_status="complete",
                evidence_references=[{"source": "prose-check"}],
                policy_revision=1,
                source_watermark="prose-check",
            )
        )
        session.flush()
        prose_run = enqueue_agent_run(
            session,
            institution_id=context["institution_id"],
            program_id=context["program_id"],
            capability="cohort_investigation",
            subject_id=second_cohort_id,
            expected_revision=1,
            trigger_reference=str(second_signal_id),
            configuration_id=setup["configuration_id"],
        )
        prose_run_id = prose_run.id

    leaked_other_uuid = str(uuid4())

    def fake_provider_prose_uuid(**kwargs):
        return {
            "summary": f"Cohort references {leaked_other_uuid} outside scope.",
            "reasons": [],
            "confidence_note": "Prose UUID rejection check.",
        }

    monkeypatch.setattr(
        worker, "generate_p3_explanation", fake_provider_prose_uuid
    )

    assert worker.execute_agent_run(
        prose_run_id, context["factory"]
    ) == "fallback"

    run2, result2, usage2 = _worker_result(context, prose_run_id)
    assert run2.status == "fallback"
    assert run2.failure_code == "unsupported_or_out_of_scope_citation"
    assert result2 is None
    assert usage2.used_units == 2


def test_worker_executes_read_tools_and_prepares_brief_for_evidence_update(
    agent_run_database_context, monkeypatch
):
    from backend.app.models.case_briefs import CaseBrief
    from backend.app.models.cases import CaseEvent, SupportCase
    from backend.app.models.learners import Enrollment, Learner
    from backend.app.models.learning_events import (
        Connector,
        LearningEvent,
        LearningEventRevision,
    )
    from backend.app.services.case_service import (
        create_support_case,
        record_case_evidence_update,
    )
    from backend.app.workers import p3_agent_run_worker as worker

    context = agent_run_database_context
    factory = context["factory"]
    institution_id = context["institution_id"]
    program_id = context["program_id"]
    cohort_id = context["cohort_id"]

    admin_id = uuid4()
    learner_id = uuid4()
    enrollment_id = uuid4()
    connector_id = uuid4()
    le_id = uuid4()
    ler_id = uuid4()
    secret_name = "p3-brief-worker-test"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_P3_BRIEF_WORKER_TEST",
        "mock-brief-credential",
    )

    with factory.begin() as session:
        session.add(UserIdentity(
            id=admin_id,
            issuer="https://p3-brief-worker.example",
            subject=f"p3-brief-{admin_id}",
        ))
        session.add(Learner(id=learner_id, institution_id=institution_id))
        session.add(Connector(
            id=connector_id,
            institution_id=institution_id,
            program_id=program_id,
            connector_key=f"conn-{uuid4().hex[:8]}",
            name="P3 Brief Test Connector",
            status="active",
            revision=1,
        ))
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
            workload_key="p3_learner_case_preparation",
            max_units=5,
            window_seconds=3600,
            enabled=True,
            revision=1,
        ))
        session.flush()
        session.add(LearningEvent(
            id=le_id,
            institution_id=institution_id,
            program_id=program_id,
            connector_id=connector_id,
            enrollment_id=enrollment_id,
            external_event_id=f"ext-{uuid4().hex[:8]}",
            latest_revision=1,
        ))
        session.flush()
        session.add(LearningEventRevision(
            id=ler_id,
            institution_id=institution_id,
            learning_event_id=le_id,
            revision=1,
            kind="attendance",
            occurred_at=datetime.now(timezone.utc),
            attendance_rate=64.0,
            missed_submissions=3,
        ))
        session.flush()

        case = create_support_case(
            session,
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=enrollment_id,
            concern="Low attendance evidence check",
        )
        updated_count = record_case_evidence_update(
            session,
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=enrollment_id,
            learning_event_revision_ids=[ler_id],
        )
        assert updated_count == 1
        session.refresh(case)
        assert case.revision == 2

        evidence_event = session.scalar(
            select(CaseEvent).where(
                CaseEvent.case_id == case.id,
                CaseEvent.event_type == "evidence_updated",
            )
        )

        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        base_profile = {
            "provider": "gemini",
            "deployment": "gemini-test-model",
            "enabled": False,
            "allowed_capabilities": ["learner_case_preparation"],
            "program_scope": str(program_id),
            "data_categories": ["case_history", "activity_timeline"],
            "timeout_seconds": 15,
            "max_tool_calls": 2,
            "max_context_items": 10,
        }
        config, rev1 = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="model",
            content=base_profile,
            credential_binding=f"secret-ref:{institution_id}:{secret_name}",
        )
        from backend.app.services.configuration_service import update_draft
        _, rev2 = update_draft(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config.id,
            expected_revision=rev1.revision,
            content={**base_profile, "enabled": True},
            preserve_credential_binding=True,
        )
        config_id = config.id
        rev1_num = rev1.revision
        rev_num = rev2.revision
        case_id = case.id
        trigger_id = evidence_event.id

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev_num,
        )
        approve_model_provider(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev_num,
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev_num,
        )
        run = enqueue_agent_run(
            session,
            institution_id=institution_id,
            program_id=program_id,
            capability="learner_case_preparation",
            subject_id=case_id,
            expected_revision=2,
            trigger_reference=str(trigger_id),
            configuration_id=config_id,
        )
        run_id = run.id

    captured_facts = {}

    def fake_brief_provider(**kwargs):
        captured_facts.update(kwargs["facts"])
        return {
            "summary": "Case preparation grounded in evidence update.",
            "reasons": ["Attendance rate 64.0 and 3 missed submissions observed."],
            "confidence_note": "Limited to recorded case and learning events.",
            "citations": [
                {
                    "source_type": "support_case",
                    "source_id": str(case_id),
                    "revision": 2,
                },
                {
                    "source_type": "learning_event_revision",
                    "source_id": str(ler_id),
                    "revision": 1,
                },
            ],
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", fake_brief_provider)

    assert worker.execute_agent_run(run_id, factory) == "validated"
    assert [t["tool"] for t in captured_facts["tool_trace"]] == [
        "read_case_history",
        "read_activity_timeline",
    ]
    assert len(captured_facts["learning_evidence"]) == 1

    with factory() as session:
        brief = session.scalar(
            select(CaseBrief).where(CaseBrief.agent_run_id == run_id)
        )
        assert brief is not None
        assert brief.generation_mode == "provider_assisted"
        assert brief.brief_content["provider_executed"] is True
        assert brief.brief_content["trigger_event_type"] == "evidence_updated"
        assert any(
            ref["source_type"] == "learning_event_revision"
            and ref["source_id"] == str(ler_id)
            for ref in brief.evidence_refs
        )


def test_p3_runtime_cycle_dispatches_and_executes_with_rollback_guard(
    agent_run_database_context, monkeypatch
):
    from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
    from backend.app.services.configuration_service import (
        rollback_configuration,
        update_draft,
    )
    from backend.app.workers import p3_agent_run_worker as worker
    from backend.app.workers import p3_runtime_worker as runtime_worker

    context = agent_run_database_context
    factory = context["factory"]
    institution_id = context["institution_id"]
    program_id = context["program_id"]
    admin_id = uuid4()
    secret_name = "p3-cycle-test"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_P3_CYCLE_TEST",
        "mock-cycle-credential",
    )

    with factory.begin() as session:
        session.add(UserIdentity(
            id=admin_id,
            issuer="https://p3-cycle-test.example",
            subject=f"p3-cycle-{admin_id}",
        ))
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
        session.add(WorkloadQuotaPolicy(
            institution_id=institution_id,
            workload_key="p3_cohort_investigation",
            max_units=5,
            window_seconds=3600,
            enabled=True,
            revision=1,
        ))
        session.flush()

        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        base_profile = {
            "provider": "gemini",
            "deployment": "gemini-test-model",
            "enabled": False,
            "allowed_capabilities": ["cohort_investigation"],
            "program_scope": str(program_id),
            "data_categories": ["cohort_metrics"],
            "timeout_seconds": 15,
            "max_tool_calls": 1,
            "max_context_items": 10,
        }
        config, rev1 = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="model",
            content=base_profile,
            credential_binding=f"secret-ref:{institution_id}:{secret_name}",
        )
        enabled_profile = {**base_profile, "enabled": True}
        _, rev2 = update_draft(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config.id,
            expected_revision=rev1.revision,
            content=enabled_profile,
            preserve_credential_binding=True,
        )
        config_id = config.id
        rev1_num = rev1.revision
        rev2_num = rev2.revision

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev2_num,
        )
        approve_model_provider(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev2_num,
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev2_num,
        )
        # Rollback creates draft rev 3; untested rollback draft cannot publish.
        rollback_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            target_revision=rev1_num,
            expected_revision=rev2_num,
        )
        with pytest.raises(ValueError, match="must pass testing before publication"):
            publish_configuration(
                session,
                access=access,
                actor_id=admin_id,
                configuration_id=config_id,
                expected_revision=rev2_num + 1,
            )

    with factory.begin() as session:
        session.add(
            P3TriggerOutbox(
                institution_id=institution_id,
                program_id=program_id,
                cohort_id=context["cohort_id"],
                source_signal_id=context["signal_id"],
                trigger_revision=1,
                capability="cohort_investigation",
                status="deferred",
                created_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
                defer_reason="provider_approval_required",
            )
        )

    def fake_cycle_provider(**kwargs):
        return {
            "summary": "Runtime cycle grounded investigation.",
            "reasons": ["Cohort signal processed via runtime cycle."],
            "confidence_note": "Deterministic bounds checked.",
            "citations": [
                {
                    "source_type": "cohort",
                    "source_id": str(context["cohort_id"]),
                    "revision": 1,
                }
            ],
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", fake_cycle_provider)
    monkeypatch.setattr(
        runtime_worker,
        "recover_findings",
        lambda limit=50: {"selected": 0, "completed": 0, "failed": 0, "skipped": 0},
    )
    monkeypatch.setattr(
        runtime_worker,
        "get_session_factory",
        lambda: factory,
    )

    summary = runtime_worker.run_cycle()
    assert summary["triggers_dispatched"] >= 1

    with factory() as session:
        saved_run = session.scalar(
            select(AgentRun).where(
                AgentRun.institution_id == institution_id,
                AgentRun.cohort_id == context["cohort_id"],
            )
        )
        assert saved_run is not None
        assert saved_run.status == "validated"


def test_p3_runtime_worker_end_to_end_quota_revocation_and_brief_fallback(
    agent_run_database_context, monkeypatch
):
    """Exercise p3_runtime_worker.run_cycle across case prep, quota limit, V-03.3 revocation, and fallback."""
    from backend.app.models.case_briefs import CaseBrief
    from backend.app.models.cases import CaseEvent, SupportCase
    from backend.app.models.learners import Enrollment, Learner
    from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
    from backend.app.services.case_brief_service import prepare_case_brief
    from backend.app.services.case_service import apply_case_action, create_support_case
    from backend.app.workers import p3_agent_run_worker as worker
    from backend.app.workers import p3_runtime_worker as runtime_worker

    context = agent_run_database_context
    factory = context["factory"]
    institution_id = context["institution_id"]
    program_id = context["program_id"]
    cohort_id = context["cohort_id"]

    admin_id = uuid4()
    counselor_id = uuid4()
    learner1_id = uuid4()
    learner2_id = uuid4()
    enrollment1_id = uuid4()
    enrollment2_id = uuid4()
    secret_name = "p3-e2e-runtime"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_P3_E2E_RUNTIME",
        "mock-e2e-runtime-secret",
    )

    with factory.begin() as session:
        session.add_all([
            UserIdentity(
                id=admin_id,
                issuer="https://p3-e2e.example",
                subject=f"admin-{admin_id}",
            ),
            UserIdentity(
                id=counselor_id,
                issuer="https://p3-e2e.example",
                subject=f"counselor-{counselor_id}",
            ),
            Learner(id=learner1_id, institution_id=institution_id),
            Learner(id=learner2_id, institution_id=institution_id),
        ])
        session.flush()
        session.add_all([
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                team_id=None,
                role="configuration_administrator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=counselor_id,
                program_id=program_id,
                team_id=None,
                role="counselor",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=counselor_id,
                program_id=program_id,
                team_id=None,
                role="academic_operations_manager",
                status="active",
                revision=1,
            ),
            Enrollment(
                id=enrollment1_id,
                institution_id=institution_id,
                learner_id=learner1_id,
                program_id=program_id,
                cohort_id=cohort_id,
                start_at=datetime.now(timezone.utc),
            ),
            Enrollment(
                id=enrollment2_id,
                institution_id=institution_id,
                learner_id=learner2_id,
                program_id=program_id,
                cohort_id=cohort_id,
                start_at=datetime.now(timezone.utc),
            ),
            # Strict quota of 1 run per hour for learner_case_preparation.
            WorkloadQuotaPolicy(
                institution_id=institution_id,
                workload_key="p3_learner_case_preparation",
                max_units=1,
                window_seconds=3600,
                enabled=True,
                revision=1,
            ),
        ])
        session.flush()

        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        base_profile = {
            "provider": "gemini",
            "deployment": "gemini-test-model",
            "enabled": False,
            "allowed_capabilities": ["learner_case_preparation"],
            "program_scope": str(program_id),
            "data_categories": ["case_history", "activity_timeline"],
            "timeout_seconds": 15,
            "max_tool_calls": 2,
            "max_context_items": 10,
        }
        config, rev1 = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="model",
            content=base_profile,
            credential_binding=f"secret-ref:{institution_id}:{secret_name}",
        )
        from backend.app.services.configuration_service import update_draft
        _, rev2 = update_draft(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config.id,
            expected_revision=rev1.revision,
            content={**base_profile, "enabled": True},
            preserve_credential_binding=True,
        )
        config_id = config.id
        rev1_num = rev1.revision
        rev_num = rev2.revision

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev_num,
        )
        approve_model_provider(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev_num,
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev_num,
        )

    # Create & assign Case 1 -> transactional P3TriggerOutbox row (deferred).
    with factory.begin() as session:
        case1 = create_support_case(
            session,
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=enrollment1_id,
            concern="Runtime cycle case 1",
        )
        apply_case_action(
            session,
            case_id=case1.id,
            institution_id=institution_id,
            program_id=program_id,
            expected_revision=1,
            action="assign",
            actor_id=str(counselor_id),
            assignee_id=str(counselor_id),
        )
        case1_id = case1.id
        # Age outbox row slightly if needed; dispatcher skips locked only.
        outbox1 = session.scalar(
            select(P3TriggerOutbox).where(P3TriggerOutbox.case_id == case1_id)
        )
        assert outbox1 is not None

    monkeypatch.setattr(
        runtime_worker,
        "recover_findings",
        lambda limit=50: {"selected": 0, "completed": 0, "failed": 0, "skipped": 0},
    )
    monkeypatch.setattr(
        runtime_worker,
        "get_session_factory",
        lambda: factory,
    )

    # 1) Mid-flight provider revocation on Case 1 (V-03.3).
    # First reserve+consume consumes the 1 quota unit, then revocation blocks persistence.
    revocation_calls = []

    def revoke_in_flight(**kwargs):
        revocation_calls.append(kwargs)
        with factory.begin() as session:
            access = resolve_effective_access(
                session, user_id=admin_id, institution_id=institution_id
            )
            revoke_model_provider(
                session,
                access=access,
                actor_id=admin_id,
                configuration_id=config_id,
                expected_revision=rev_num,
                reason="V-03.3 in-flight disablement",
            )
        return {
            "summary": "Should be blocked by revocation.",
            "reasons": [],
            "confidence_note": "Blocked.",
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", revoke_in_flight)
    cycle1 = runtime_worker.run_cycle()
    assert cycle1["triggers_dispatched"] >= 1
    assert len(revocation_calls) == 1

    with factory() as session:
        run1 = session.scalar(
            select(AgentRun).where(AgentRun.case_id == case1_id)
        )
        assert run1 is not None
        assert run1.status == "fallback"
        assert run1.failure_code == "provider_approval_missing_or_revoked"
        assert session.scalar(
            select(AgentRunResult).where(AgentRunResult.agent_run_id == run1.id)
        ) is None
        # Staff workflow remains usable: deterministic fallback brief works.
        fallback_brief = prepare_case_brief(
            session,
            agent_run_id=run1.id,
            institution_id=institution_id,
            program_id=program_id,
        )
        session.commit()
        assert fallback_brief.generation_mode == "deterministic"
        assert fallback_brief.brief_content["provider_executed"] is False

    # 2) Rollback -> new enabled draft -> test -> approve -> publish, then verify quota exhaustion.
    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        from backend.app.services.configuration_service import (
            rollback_configuration,
            update_draft,
        )
        _, rb_rev = rollback_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            target_revision=rev1_num,
            expected_revision=rev_num,
        )
        _, rev4 = update_draft(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rb_rev.revision,
            content={
                "provider": "gemini",
                "deployment": "gemini-test-model",
                "enabled": True,
                "allowed_capabilities": ["learner_case_preparation"],
                "program_scope": str(program_id),
                "data_categories": ["case_history", "activity_timeline"],
                "timeout_seconds": 15,
                "max_tool_calls": 2,
                "max_context_items": 10,
            },
            preserve_credential_binding=True,
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev4.revision,
        )
        approve_model_provider(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev4.revision,
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=rev4.revision,
        )
        case2 = create_support_case(
            session,
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=enrollment2_id,
            concern="Runtime cycle case 2 quota check",
        )
        apply_case_action(
            session,
            case_id=case2.id,
            institution_id=institution_id,
            program_id=program_id,
            expected_revision=1,
            action="assign",
            actor_id=str(counselor_id),
            assignee_id=str(counselor_id),
        )
        case2_id = case2.id

    quota_provider_calls = []
    monkeypatch.setattr(
        worker,
        "generate_p3_explanation",
        lambda **kwargs: quota_provider_calls.append(kwargs) or {},
    )
    cycle2 = runtime_worker.run_cycle()
    assert cycle2["triggers_dispatched"] >= 1
    assert len(quota_provider_calls) == 0

    with factory() as session:
        run2 = session.scalar(
            select(AgentRun).where(AgentRun.case_id == case2_id)
        )
        assert run2 is not None
        assert run2.status == "fallback"
        assert run2.failure_code == "Institution workload quota exceeded."

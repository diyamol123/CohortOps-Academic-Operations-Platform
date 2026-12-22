"""PostgreSQL integration tests for revision-aware event ingestion."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.models.learners import Learner, Enrollment
from backend.app.models.teams import Team
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.services.learning_event_service import (
    ingest_learning_event,
    LearningEventRevisionConflict,
    LearningEventSourceConflict,
)


@pytest.fixture
def event_context():
    factory = get_session_factory()
    ids = {
        "institution": uuid4(),
        "program": uuid4(),
        "cohort": uuid4(),
        "learner": uuid4(),
        "enrollment": uuid4(),
        "connector": uuid4(),
    }

    with factory() as session:
        institution = Institution(
            id=ids["institution"],
            name="Integration Test Institution",
            code=f"TEST-{uuid4().hex[:10]}",
        )
        session.add(institution)
        session.flush()

        program = Program(
            id=ids["program"],
            institution_id=ids["institution"],
            name="Integration Test Program",
            code=f"PRG-{uuid4().hex[:8]}",
        )
        session.add(program)
        session.flush()

        cohort = Cohort(
            id=ids["cohort"],
            institution_id=ids["institution"],
            program_id=ids["program"],
            name=f"Test Cohort {uuid4().hex[:8]}",
            academic_year="2026-2027",
            code=f"COH-{uuid4().hex[:8]}",
        )
        session.add(cohort)
        session.flush()

        learner = Learner(
            id=ids["learner"],
            institution_id=ids["institution"],
        )
        session.add(learner)
        session.flush()

        enrollment = Enrollment(
            id=ids["enrollment"],
            institution_id=ids["institution"],
            learner_id=ids["learner"],
            program_id=ids["program"],
            cohort_id=ids["cohort"],
            start_at=datetime.now(timezone.utc),
        )
        session.add(enrollment)

        connector = Connector(
            id=ids["connector"],
            institution_id=ids["institution"],
            program_id=ids["program"],
            connector_key=f"TEST-CONN-{uuid4().hex[:8]}",
            name="Integration Test Connector",
        )
        session.add(connector)
        session.commit()

    yield {"factory": factory, **ids}

    with factory.begin() as session:
        session.execute(
            delete(LearningEventRevision).where(
                LearningEventRevision.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(LearningEvent).where(
                LearningEvent.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(Connector).where(
                Connector.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(Enrollment).where(
                Enrollment.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(Learner).where(
                Learner.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(Cohort).where(
                Cohort.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(Program).where(
                Program.institution_id == ids["institution"]
            )
        )
        session.execute(
            delete(Institution).where(
                Institution.id == ids["institution"]
            )
        )


def submit_event(
    context,
    revision,
    external_id="source-event-001",
    *,
    occurred_at=None,
    kind="attendance_recorded",
    provenance=None,
    attendance_rate=None,
    return_status=False,
):
    with context["factory"]() as session:
        return ingest_learning_event(
            session,
            institution_id=context["institution"],
            program_id=context["program"],
            connector_id=context["connector"],
            enrollment_id=context["enrollment"],
            external_event_id=external_id,
            revision=revision,
            kind=kind,
            occurred_at=occurred_at or datetime.now(timezone.utc),
            provenance=(
                provenance
                if provenance is not None
                else {"source": "integration-test"}
            ),
            attendance_rate=attendance_rate,
            return_status=return_status,
        )


def get_event_state(context, external_id="source-event-001"):
    with context["factory"]() as session:
        event = session.execute(
            select(LearningEvent).where(
                LearningEvent.institution_id == context["institution"],
                LearningEvent.connector_id == context["connector"],
                LearningEvent.external_event_id == external_id,
            )
        ).scalar_one()

        revisions = session.execute(
            select(LearningEventRevision)
            .where(
                LearningEventRevision.learning_event_id == event.id
            )
            .order_by(LearningEventRevision.revision)
        ).scalars().all()

        return event.latest_revision, [item.revision for item in revisions]


def test_accepts_sequential_revisions_and_preserves_history(event_context):
    first = submit_event(event_context, 1)
    second = submit_event(event_context, 2)
    third = submit_event(event_context, 3)

    assert first.revision == 1
    assert second.revision == 2
    assert third.revision == 3

    latest, history = get_event_state(event_context)

    assert latest == 3
    assert history == [1, 2, 3]


def test_exact_duplicate_revision_is_a_no_op(event_context):
    timestamp = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)

    original = submit_event(
        event_context, 1, "exact-replay-event",
        occurred_at=timestamp,
    )

    replay, created = submit_event(
        event_context, 1, "exact-replay-event",
        occurred_at=timestamp,
        provenance={
            "source": "integration-test",
            "connector_key": "TEST-CONN",
            "configuration_revision": 2,
        },
        return_status=True,
    )

    assert replay.id == original.id
    assert created is False

    latest, history = get_event_state(event_context, "exact-replay-event")
    assert latest == 1
    assert history == [1]


def test_duplicate_revision_with_changed_content_is_rejected(event_context):
    timestamp = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)

    submit_event(
        event_context, 1, "changed-replay-event",
        occurred_at=timestamp,
    )

    with pytest.raises(LearningEventRevisionConflict):
        submit_event(
            event_context, 1, "changed-replay-event",
            occurred_at=timestamp,
            kind="attendance_absent",
        )

    latest, history = get_event_state(event_context, "changed-replay-event")
    assert latest == 1
    assert history == [1]


def test_rejects_skipped_revision_and_rolls_back(event_context):
    submit_event(event_context, 1)

    with pytest.raises(LearningEventRevisionConflict):
        submit_event(event_context, 3)

    latest, history = get_event_state(event_context)

    assert latest == 1
    assert history == [1]


def test_rejects_connector_from_another_institution(event_context):
    with pytest.raises(LearningEventSourceConflict):
        with event_context["factory"]() as session:
            ingest_learning_event(
                session,
                institution_id=uuid4(),
                program_id=event_context["program"],
                connector_id=event_context["connector"],
                enrollment_id=event_context["enrollment"],
                external_event_id="wrong-institution-event",
                revision=1,
                kind="attendance_recorded",
                occurred_at=datetime.now(timezone.utc),
                provenance={"source": "integration-test"},
            )

    with event_context["factory"]() as session:
        result = session.execute(
            select(LearningEvent).where(
                LearningEvent.external_event_id == "wrong-institution-event"
            )
        ).scalar_one_or_none()

        assert result is None


def test_rejects_reassignment_of_existing_source_event(event_context):
    submit_event(event_context, 1)

    with pytest.raises(LearningEventSourceConflict):
        with event_context["factory"]() as session:
            ingest_learning_event(
                session,
                institution_id=event_context["institution"],
                program_id=event_context["program"],
                connector_id=event_context["connector"],
                enrollment_id=uuid4(),
                external_event_id="source-event-001",
                revision=2,
                kind="attendance_recorded",
                occurred_at=datetime.now(timezone.utc),
                provenance={"source": "integration-test"},
            )

    latest, history = get_event_state(event_context)

    assert latest == 1
    assert history == [1]


def test_rejects_naive_source_timestamp(event_context):
    with pytest.raises(ValueError, match="timezone"):
        with event_context["factory"]() as session:
            ingest_learning_event(
                session,
                institution_id=event_context["institution"],
                program_id=event_context["program"],
                connector_id=event_context["connector"],
                enrollment_id=event_context["enrollment"],
                external_event_id="naive-time-event",
                revision=1,
                kind="attendance_recorded",
                occurred_at=datetime.now(),
                provenance={"source": "integration-test"},
            )


def test_concurrent_duplicate_revision_is_idempotent(event_context):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)
    timestamp = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)

    def concurrent_submit():
        barrier.wait(timeout=10)
        _, created = submit_event(
            event_context,
            1,
            "concurrent-event-001",
            occurred_at=timestamp,
            return_status=True,
        )
        return "created" if created else "replayed"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: concurrent_submit(), range(2)))

    assert results.count("created") == 1
    assert results.count("replayed") == 1

    latest, history = get_event_state(
        event_context, "concurrent-event-001"
    )
    assert latest == 1
    assert history == [1]


# ---------- Signal database constraint tests ----------

from sqlalchemy.exc import IntegrityError

from backend.app.models.signals import Signal


@pytest.fixture
def signal_context(event_context):
    yield event_context

    with event_context["factory"].begin() as session:
        session.execute(
            delete(Signal).where(
                Signal.institution_id == event_context["institution"]
            )
        )


def make_signal(context, **overrides):
    values = {
        "institution_id": context["institution"],
        "program_id": context["program"],
        "enrollment_id": context["enrollment"],
        "cohort_id": None,
        "concern": "low_attendance",
        "measured_at": datetime.now(timezone.utc),
        "coverage_status": "complete",
        "evidence_references": [],
        "policy_revision": 1,
        "source_watermark": "integration-test-watermark",
    }
    values.update(overrides)
    return Signal(**values)


def test_accepts_enrollment_level_signal(signal_context):
    with signal_context["factory"].begin() as session:
        signal = make_signal(signal_context)
        session.add(signal)
        session.flush()
        signal_id = signal.id

    with signal_context["factory"]() as session:
        stored = session.get(Signal, signal_id)
        assert stored is not None
        assert stored.enrollment_id == signal_context["enrollment"]
        assert stored.cohort_id is None


def test_accepts_cohort_level_signal(signal_context):
    with signal_context["factory"].begin() as session:
        signal = make_signal(
            signal_context,
            enrollment_id=None,
            cohort_id=signal_context["cohort"],
            coverage_status="partial",
        )
        session.add(signal)
        session.flush()
        signal_id = signal.id

    with signal_context["factory"]() as session:
        stored = session.get(Signal, signal_id)
        assert stored is not None
        assert stored.enrollment_id is None
        assert stored.cohort_id == signal_context["cohort"]
        assert stored.coverage_status == "partial"


def test_rejects_signal_with_both_targets(signal_context):
    with pytest.raises(IntegrityError):
        with signal_context["factory"].begin() as session:
            session.add(
                make_signal(
                    signal_context,
                    cohort_id=signal_context["cohort"],
                )
            )
            session.flush()


def test_rejects_signal_without_target(signal_context):
    with pytest.raises(IntegrityError):
        with signal_context["factory"].begin() as session:
            session.add(
                make_signal(
                    signal_context,
                    enrollment_id=None,
                )
            )
            session.flush()


def test_rejects_invalid_coverage_status(signal_context):
    with pytest.raises(IntegrityError):
        with signal_context["factory"].begin() as session:
            session.add(
                make_signal(
                    signal_context,
                    coverage_status="unknown-ish",
                )
            )
            session.flush()


def test_rejects_cross_institution_signal_target(signal_context):
    with pytest.raises(IntegrityError):
        with signal_context["factory"].begin() as session:
            session.add(
                make_signal(
                    signal_context,
                    institution_id=uuid4(),
                )
            )
            session.flush()


# ============================================================
# P1 SUPPORT CASE LIFECYCLE INTEGRATION TESTS
# ============================================================

from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
from backend.app.services.case_service import (
    ActiveCaseConflict,
    CaseNotFound,
    CaseRevisionConflict,
    CaseValidationError,
    InvalidCaseTransition,
    apply_case_action,
    create_follow_up,
    create_support_case,
    update_follow_up,
)


@pytest.fixture
def case_context(event_context):
    """Reuse the academic fixture and provide scoped test teams."""
    with event_context["factory"].begin() as session:
        session.add_all([
            Team(
                institution_id=event_context["institution"],
                program_id=event_context["program"],
                id=team_id,
                name=team_id.replace("-", " ").title(),
                status="active",
            )
            for team_id in ("team-a", "team-b", "student-support")
        ])

    yield event_context

    with event_context["factory"].begin() as session:
        session.execute(
            delete(FollowUp).where(
                FollowUp.institution_id == event_context["institution"]
            )
        )
        session.execute(
            delete(P3TriggerOutbox).where(
                P3TriggerOutbox.institution_id == event_context["institution"]
            )
        )
        session.execute(
            delete(CaseEvent).where(
                CaseEvent.institution_id == event_context["institution"]
            )
        )
        session.execute(
            delete(SupportCase).where(
                SupportCase.institution_id == event_context["institution"]
            )
        )
        session.execute(
            delete(Team).where(
                Team.institution_id == event_context["institution"]
            )
        )


def create_test_case(context, concern="attendance"):
    with context["factory"]() as session:
        return create_support_case(
            session,
            institution_id=context["institution"],
            program_id=context["program"],
            enrollment_id=context["enrollment"],
            concern=concern,
            actor_id="test-admin",
        )


def perform_case_action(context, case_id, revision, action, **kwargs):
    with context["factory"]() as session:
        return apply_case_action(
            session,
            case_id=case_id,
            institution_id=context["institution"],
            program_id=context["program"],
            expected_revision=revision,
            action=action,
            actor_id="test-admin",
            **kwargs,
        )


def read_case_history(context, case_id):
    with context["factory"]() as session:
        case = session.execute(
            select(SupportCase).where(SupportCase.id == case_id)
        ).scalar_one()

        events = session.execute(
            select(CaseEvent)
            .where(CaseEvent.case_id == case_id)
            .order_by(CaseEvent.revision)
        ).scalars().all()

        return case, events


def test_case_creation_persists_initial_event(case_context):
    case = create_test_case(case_context)

    stored_case, events = read_case_history(case_context, case.id)

    assert stored_case.status == "new"
    assert stored_case.revision == 1
    assert len(events) == 1
    assert events[0].event_type == "case_created"
    assert events[0].to_status == "new"


def test_complete_case_lifecycle_and_durable_history(case_context):
    case = create_test_case(case_context)

    assigned = perform_case_action(
        case_context, case.id, 1, "assign",
        team_id="student-support",
        assignee_id="advisor-01",
    )
    assert assigned.status == "assigned"
    assert assigned.revision == 2

    started = perform_case_action(
        case_context, case.id, 2, "start"
    )
    assert started.status == "in_progress"
    assert started.revision == 3

    with case_context["factory"]() as session:
        follow_up = create_follow_up(
            session,
            case_id=case.id,
            institution_id=case_context["institution"],
            program_id=case_context["program"],
            expected_revision=3,
            title="Contact learner",
            owner_id="advisor-02",
        )

    stored_case, _ = read_case_history(case_context, case.id)
    assert stored_case.status == "awaiting_follow_up"
    assert stored_case.revision == 4

    with case_context["factory"]() as session:
        updated_follow_up = update_follow_up(
            session,
            follow_up_id=follow_up.id,
            institution_id=case_context["institution"],
            program_id=case_context["program"],
            expected_revision=1,
            status="completed",
            owner_id="advisor-02",
        )

    assert updated_follow_up.status == "completed"
    assert updated_follow_up.revision == 2

    resolved = perform_case_action(
        case_context, case.id, 4, "resolve",
        disposition="Learner contacted and support provided",
    )
    assert resolved.status == "resolved"
    assert resolved.revision == 5

    reopened = perform_case_action(
        case_context, case.id, 5, "reopen",
        reason="Concern reported again",
    )
    assert reopened.status == "new"
    assert reopened.revision == 6

    stored_case, events = read_case_history(case_context, case.id)

    assert stored_case.status == "new"
    assert [event.revision for event in events] == [1, 2, 3, 4, 5, 6]
    assert [
        event.event_type for event in events
    ] == [
        "case_created",
        "assign",
        "start",
        "follow_up_scheduled",
        "resolve",
        "reopen",
    ]


def test_duplicate_active_case_is_rejected(case_context):
    create_test_case(case_context)

    with pytest.raises(ActiveCaseConflict):
        create_test_case(case_context)


def test_resolved_case_allows_new_active_case(case_context):
    first = create_test_case(case_context)

    perform_case_action(
        case_context, first.id, 1, "assign",
        team_id="student-support",
    )
    perform_case_action(
        case_context, first.id, 2, "resolve",
        disposition="Resolved",
    )

    second = create_test_case(case_context)

    assert second.id != first.id
    assert second.status == "new"


def test_stale_case_revision_is_rejected(case_context):
    case = create_test_case(case_context)

    perform_case_action(
        case_context, case.id, 1, "assign",
        team_id="student-support",
    )

    with pytest.raises(CaseRevisionConflict):
        perform_case_action(
            case_context, case.id, 1, "start"
        )

    stored_case, events = read_case_history(case_context, case.id)
    assert stored_case.status == "assigned"
    assert stored_case.revision == 2
    assert len(events) == 2


def test_invalid_transition_does_not_change_case(case_context):
    case = create_test_case(case_context)

    with pytest.raises(InvalidCaseTransition):
        perform_case_action(
            case_context, case.id, 1, "start"
        )

    stored_case, events = read_case_history(case_context, case.id)
    assert stored_case.status == "new"
    assert stored_case.revision == 1
    assert len(events) == 1


def test_reopening_requires_reason(case_context):
    case = create_test_case(case_context)

    perform_case_action(
        case_context, case.id, 1, "assign",
        team_id="student-support",
    )
    perform_case_action(
        case_context, case.id, 2, "resolve",
        disposition="Resolved",
    )

    with pytest.raises(CaseValidationError):
        perform_case_action(
            case_context, case.id, 3, "reopen"
        )

    stored_case, events = read_case_history(case_context, case.id)
    assert stored_case.status == "resolved"
    assert stored_case.revision == 3
    assert len(events) == 3


def test_case_lookup_cannot_cross_institution_scope(case_context):
    case = create_test_case(case_context)

    with pytest.raises(CaseNotFound):
        with case_context["factory"]() as session:
            apply_case_action(
                session,
                case_id=case.id,
                institution_id=uuid4(),
                program_id=case_context["program"],
                expected_revision=1,
                action="assign",
                team_id="student-support",
            )

    stored_case, events = read_case_history(case_context, case.id)
    assert stored_case.status == "new"
    assert len(events) == 1


def test_follow_up_has_independent_revision(case_context):
    case = create_test_case(case_context)

    perform_case_action(
        case_context, case.id, 1, "assign",
        team_id="student-support",
    )

    with case_context["factory"]() as session:
        follow_up = create_follow_up(
            session,
            case_id=case.id,
            institution_id=case_context["institution"],
            program_id=case_context["program"],
            expected_revision=2,
            title="Schedule learner meeting",
        )

    with case_context["factory"]() as session:
        with pytest.raises(CaseRevisionConflict):
            update_follow_up(
                session,
                follow_up_id=follow_up.id,
                institution_id=case_context["institution"],
                program_id=case_context["program"],
                expected_revision=9,
                status="completed",
            )

    with case_context["factory"]() as session:
        stored_follow_up = session.execute(
            select(FollowUp).where(FollowUp.id == follow_up.id)
        ).scalar_one()

    assert stored_follow_up.status == "open"
    assert stored_follow_up.revision == 1


def test_case_action_requires_positive_expected_revision(case_context):
    case = create_test_case(case_context)

    with pytest.raises(CaseValidationError):
        perform_case_action(
            case_context, case.id, 0, "assign",
            team_id="student-support",
        )

    stored_case, events = read_case_history(case_context, case.id)
    assert stored_case.revision == 1
    assert len(events) == 1


def test_database_scope_filter_returns_only_authorized_team_cases(
    case_context,
):
    from backend.app.models.access import AccessGrant, UserIdentity
    from backend.app.services.scope_service import (
        apply_scope_filter,
        resolve_effective_access,
    )

    user_id = uuid4()

    case_a = create_test_case(case_context, concern="team-a-case")
    case_b = create_test_case(case_context, concern="team-b-case")

    with case_context["factory"].begin() as session:
        session.get(SupportCase, case_a.id).team_id = "team-a"
        session.get(SupportCase, case_b.id).team_id = "team-b"

        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://scope-test.example",
                subject=f"scope-user-{user_id}",
            )
        )
        session.flush()

        session.add(
            AccessGrant(
                institution_id=case_context["institution"],
                user_id=user_id,
                program_id=case_context["program"],
                team_id="team-a",
                role="counselor",
                status="active",
                revision=1,
            )
        )

    with case_context["factory"]() as session:
        access = resolve_effective_access(
            session,
            user_id=user_id,
            institution_id=case_context["institution"],
        )

        statement = apply_scope_filter(
            select(SupportCase),
            SupportCase,
            access,
        )

        visible_cases = session.execute(statement).scalars().all()

        assert {case.id for case in visible_cases} == {case_a.id}

    with case_context["factory"].begin() as session:
        session.execute(
            delete(AccessGrant).where(AccessGrant.user_id == user_id)
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )


def test_database_scope_filter_returns_no_rows_after_revocation(
    case_context,
):
    from backend.app.models.access import AccessGrant, UserIdentity
    from backend.app.services.scope_service import (
        apply_scope_filter,
        resolve_effective_access,
    )

    user_id = uuid4()
    case = create_test_case(case_context)

    with case_context["factory"].begin() as session:
        session.get(SupportCase, case.id).team_id = "team-a"

        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://scope-test.example",
                subject=f"revoked-user-{user_id}",
            )
        )
        session.flush()

        grant = AccessGrant(
            institution_id=case_context["institution"],
            user_id=user_id,
            program_id=case_context["program"],
            team_id="team-a",
            role="counselor",
            status="active",
            revision=1,
        )
        session.add(grant)
        session.flush()
        grant_id = grant.id

    with case_context["factory"]() as session:
        before = resolve_effective_access(
            session,
            user_id=user_id,
            institution_id=case_context["institution"],
        )
        visible = session.execute(
            apply_scope_filter(select(SupportCase), SupportCase, before)
        ).scalars().all()
        assert {item.id for item in visible} == {case.id}

    with case_context["factory"].begin() as session:
        grant = session.get(AccessGrant, grant_id)
        grant.status = "revoked"
        grant.revoked_at = datetime.now(timezone.utc)
        grant.revision += 1

    with case_context["factory"]() as session:
        after = resolve_effective_access(
            session,
            user_id=user_id,
            institution_id=case_context["institution"],
        )
        visible = session.execute(
            apply_scope_filter(select(SupportCase), SupportCase, after)
        ).scalars().all()

        assert visible == []

    with case_context["factory"].begin() as session:
        session.execute(
            delete(AccessGrant).where(AccessGrant.user_id == user_id)
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )


def test_database_scope_filter_returns_no_rows_without_grants(case_context):
    from backend.app.models.access import UserIdentity
    from backend.app.services.scope_service import (
        apply_scope_filter,
        resolve_effective_access,
    )

    user_id = uuid4()
    create_test_case(case_context)

    with case_context["factory"].begin() as session:
        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://scope-test.example",
                subject=f"no-grant-user-{user_id}",
            )
        )

    with case_context["factory"]() as session:
        access = resolve_effective_access(
            session,
            user_id=user_id,
            institution_id=case_context["institution"],
        )
        visible = session.execute(
            apply_scope_filter(select(SupportCase), SupportCase, access)
        ).scalars().all()

        assert visible == []

    with case_context["factory"].begin() as session:
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )


def test_database_scope_filter_blocks_second_institution(case_context):
    from backend.app.models.access import AccessGrant, UserIdentity
    from backend.app.models.academic import Institution, Program, Cohort
    from backend.app.models.learners import Learner, Enrollment
    from backend.app.services.scope_service import (
        apply_scope_filter,
        resolve_effective_access,
    )

    user_id = uuid4()
    other_ids = {
        "institution": uuid4(),
        "program": uuid4(),
        "cohort": uuid4(),
        "learner": uuid4(),
        "enrollment": uuid4(),
        "case": uuid4(),
    }

    own_case = create_test_case(case_context)

    with case_context["factory"].begin() as session:
        session.get(SupportCase, own_case.id).team_id = "team-a"

        session.add(
            Institution(
                id=other_ids["institution"],
                name="Second Scope Test Institution",
                code=f"OTHER-{uuid4().hex[:10]}",
            )
        )
        session.flush()

        session.add(
            Program(
                id=other_ids["program"],
                institution_id=other_ids["institution"],
                name="Second Institution Program",
                code=f"OPRG-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            Team(
                institution_id=other_ids["institution"],
                program_id=other_ids["program"],
                id="team-a",
                name="Second Institution Team A",
                status="active",
            )
        )
        session.flush()

        session.add(
            Cohort(
                id=other_ids["cohort"],
                institution_id=other_ids["institution"],
                program_id=other_ids["program"],
                name="Second Institution Cohort",
                academic_year="2026-2027",
                code=f"OCOH-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            Learner(
                id=other_ids["learner"],
                institution_id=other_ids["institution"],
            )
        )
        session.flush()

        session.add(
            Enrollment(
                id=other_ids["enrollment"],
                institution_id=other_ids["institution"],
                learner_id=other_ids["learner"],
                program_id=other_ids["program"],
                cohort_id=other_ids["cohort"],
                start_at=datetime.now(timezone.utc),
            )
        )
        session.flush()

        session.add(
            SupportCase(
                id=other_ids["case"],
                institution_id=other_ids["institution"],
                program_id=other_ids["program"],
                enrollment_id=other_ids["enrollment"],
                concern="other-institution-case",
                team_id="team-a",
            )
        )

        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://scope-test.example",
                subject=f"institution-scope-user-{user_id}",
            )
        )
        session.flush()

        session.add(
            AccessGrant(
                institution_id=case_context["institution"],
                user_id=user_id,
                program_id=case_context["program"],
                team_id="team-a",
                role="counselor",
                status="active",
                revision=1,
            )
        )

    try:
        with case_context["factory"]() as session:
            access = resolve_effective_access(
                session,
                user_id=user_id,
                institution_id=case_context["institution"],
            )

            visible = session.execute(
                apply_scope_filter(
                    select(SupportCase),
                    SupportCase,
                    access,
                )
            ).scalars().all()

            visible_ids = {item.id for item in visible}

            assert own_case.id in visible_ids
            assert other_ids["case"] not in visible_ids
            assert visible_ids == {own_case.id}
    finally:
        with case_context["factory"].begin() as session:
            session.execute(
                delete(AccessGrant).where(AccessGrant.user_id == user_id)
            )
            session.execute(
                delete(UserIdentity).where(UserIdentity.id == user_id)
            )
            session.execute(
                delete(SupportCase).where(
                    SupportCase.id == other_ids["case"]
                )
            )
            session.execute(
                delete(Enrollment).where(
                    Enrollment.id == other_ids["enrollment"]
                )
            )
            session.execute(
                delete(Learner).where(
                    Learner.id == other_ids["learner"]
                )
            )
            session.execute(
                delete(Cohort).where(
                    Cohort.id == other_ids["cohort"]
                )
            )
            session.execute(
                delete(Team).where(
                    Team.institution_id == other_ids["institution"]
                )
            )
            session.execute(
                delete(Program).where(
                    Program.id == other_ids["program"]
                )
            )
            session.execute(
                delete(Institution).where(
                    Institution.id == other_ids["institution"]
                )
            )


# ---------- Role-specific case visibility authorization tests ----------

def _create_case_visibility_grant(context, role, user_id, team_id="team-a", cohort_id=None):
    from backend.app.models.access import AccessGrant, UserIdentity

    with context["factory"].begin() as session:
        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://case-authorization-test.example",
                subject=f"{role}-{user_id}",
            )
        )
        session.flush()

        session.add(
            AccessGrant(
                institution_id=context["institution"],
                user_id=user_id,
                program_id=context["program"],
                cohort_id=cohort_id,
                team_id=team_id,
                role=role,
                status="active",
                revision=1,
            )
        )


def _set_case_assignment(context, case_id, team_id, assignee_id=None):
    with context["factory"].begin() as session:
        case = session.get(SupportCase, case_id)
        case.team_id = team_id
        case.assignee_id = (
            str(assignee_id) if assignee_id is not None else None
        )


def _visible_case_ids(context, user_id):
    from backend.app.services.scope_service import resolve_effective_access
    from backend.app.services.case_authorization_service import (
        apply_case_visibility_filter,
    )

    with context["factory"]() as session:
        access = resolve_effective_access(
            session,
            user_id=user_id,
            institution_id=context["institution"],
        )

        return {
            case.id
            for case in session.execute(
                apply_case_visibility_filter(
                    select(SupportCase), access
                )
            ).scalars().all()
        }


def test_counselor_sees_own_cases_and_permitted_team_cases(case_context):
    user_id = uuid4()

    own_case = create_test_case(case_context, "counselor-own")
    team_case = create_test_case(case_context, "counselor-team")
    other_team_case = create_test_case(case_context, "counselor-other-team")

    _set_case_assignment(case_context, own_case.id, "team-b", user_id)
    _set_case_assignment(case_context, team_case.id, "team-a")
    _set_case_assignment(case_context, other_team_case.id, "team-b")

    _create_case_visibility_grant(
        case_context, "counselor", user_id, "team-a"
    )

    visible = _visible_case_ids(case_context, user_id)

    assert own_case.id in visible
    assert team_case.id in visible
    assert other_team_case.id not in visible

    with case_context["factory"].begin() as session:
        from backend.app.models.access import AccessGrant, UserIdentity
        session.execute(
            delete(AccessGrant).where(AccessGrant.user_id == user_id)
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )


def test_program_owner_sees_only_granted_program_cases(case_context):
    from backend.app.models.access import AccessGrant, UserIdentity
    from backend.app.models.academic import Institution, Program
    from backend.app.models.learners import Learner, Enrollment
    from backend.app.models.cases import SupportCase

    user_id = uuid4()
    own_case = create_test_case(case_context, "owner-own-program")

    other_ids = {
        "institution": uuid4(),
        "program": uuid4(),
        "cohort": uuid4(),
        "learner": uuid4(),
        "enrollment": uuid4(),
        "case": uuid4(),
    }

    with case_context["factory"].begin() as session:
        session.add(
            Institution(
                id=other_ids["institution"],
                name="Owner Scope Test Institution",
                code=f"OWN-{uuid4().hex[:10]}",
            )
        )
        session.flush()

        session.add(
            Program(
                id=other_ids["program"],
                institution_id=other_ids["institution"],
                name="Other Program",
                code=f"OP-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        from backend.app.models.academic import Cohort
        from datetime import datetime, timezone

        session.add(
            Cohort(
                id=other_ids["cohort"],
                institution_id=other_ids["institution"],
                program_id=other_ids["program"],
                name="Other Cohort",
                academic_year="2026",
                code=f"OC-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            Learner(
                id=other_ids["learner"],
                institution_id=other_ids["institution"],
            )
        )
        session.flush()

        session.add(
            Enrollment(
                id=other_ids["enrollment"],
                institution_id=other_ids["institution"],
                learner_id=other_ids["learner"],
                program_id=other_ids["program"],
                cohort_id=other_ids["cohort"],
                start_at=datetime.now(timezone.utc),
            )
        )
        session.flush()

        session.add(
            SupportCase(
                id=other_ids["case"],
                institution_id=other_ids["institution"],
                program_id=other_ids["program"],
                enrollment_id=other_ids["enrollment"],
                concern="owner-other-institution",
                status="new",
                revision=1,
            )
        )

        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://case-authorization-test.example",
                subject=f"program-owner-{user_id}",
            )
        )
        session.flush()

        session.add(
            AccessGrant(
                institution_id=case_context["institution"],
                user_id=user_id,
                program_id=case_context["program"],
                role="program_owner",
                status="active",
                revision=1,
            )
        )

    visible = _visible_case_ids(case_context, user_id)

    assert own_case.id in visible
    assert other_ids["case"] not in visible

    with case_context["factory"].begin() as session:
        session.execute(
            delete(AccessGrant).where(AccessGrant.user_id == user_id)
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )
        session.execute(
            delete(SupportCase).where(
                SupportCase.id == other_ids["case"]
            )
        )
        session.execute(
            delete(Enrollment).where(
                Enrollment.id == other_ids["enrollment"]
            )
        )
        session.execute(
            delete(Learner).where(
                Learner.id == other_ids["learner"]
            )
        )
        session.execute(
            delete(Cohort).where(
                Cohort.id == other_ids["cohort"]
            )
        )
        session.execute(
            delete(Program).where(
                Program.id == other_ids["program"]
            )
        )
        session.execute(
            delete(Institution).where(
                Institution.id == other_ids["institution"]
            )
        )


def test_academic_operations_manager_is_limited_to_delegated_team(
    case_context,
):
    user_id = uuid4()

    team_a_case = create_test_case(case_context, "manager-team-a")
    team_b_case = create_test_case(case_context, "manager-team-b")

    _set_case_assignment(case_context, team_a_case.id, "team-a")
    _set_case_assignment(case_context, team_b_case.id, "team-b")

    _create_case_visibility_grant(
        case_context,
        "academic_operations_manager",
        user_id,
        "team-a",
    )

    visible = _visible_case_ids(case_context, user_id)

    assert team_a_case.id in visible
    assert team_b_case.id not in visible

    with case_context["factory"].begin() as session:
        from backend.app.models.access import AccessGrant, UserIdentity
        session.execute(
            delete(AccessGrant).where(AccessGrant.user_id == user_id)
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )


def test_unsupported_and_unscoped_roles_see_no_cases(case_context):
    from backend.app.models.access import AccessGrant, UserIdentity

    user_id = uuid4()
    create_test_case(case_context, "unsupported-role")

    with case_context["factory"].begin() as session:
        session.add(
            UserIdentity(
                id=user_id,
                issuer="https://case-authorization-test.example",
                subject=f"auditor-{user_id}",
            )
        )
        session.flush()

        session.add(
            AccessGrant(
                institution_id=case_context["institution"],
                user_id=user_id,
                role="auditor",
                status="active",
                revision=1,
            )
        )

    assert _visible_case_ids(case_context, user_id) == set()

    with case_context["factory"].begin() as session:
        session.execute(
            delete(AccessGrant).where(AccessGrant.user_id == user_id)
        )
        session.execute(
            delete(UserIdentity).where(UserIdentity.id == user_id)
        )


def test_counselor_cohort_grant_cannot_see_another_cohorts_cases(case_context):
    from datetime import datetime, timezone
    from backend.app.models.academic import Cohort
    from backend.app.models.learners import Learner, Enrollment
    from backend.app.models.access import AccessGrant, UserIdentity

    user_id = uuid4()
    other_cohort_id = uuid4()
    other_learner_id = uuid4()
    other_enrollment_id = uuid4()

    cohort_a_case = create_test_case(case_context, "cohort-a-concern")

    with case_context["factory"].begin() as session:
        session.add(
            Cohort(
                id=other_cohort_id,
                institution_id=case_context["institution"],
                program_id=case_context["program"],
                name="Cohort B",
                academic_year="2026",
                code=f"CB-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            Learner(
                id=other_learner_id,
                institution_id=case_context["institution"],
            )
        )
        session.flush()

        session.add(
            Enrollment(
                id=other_enrollment_id,
                institution_id=case_context["institution"],
                learner_id=other_learner_id,
                program_id=case_context["program"],
                cohort_id=other_cohort_id,
                start_at=datetime.now(timezone.utc),
            )
        )
        session.flush()

    with case_context["factory"]() as session:
        cohort_b_case = create_support_case(
            session,
            institution_id=case_context["institution"],
            program_id=case_context["program"],
            enrollment_id=other_enrollment_id,
            concern="cohort-b-concern",
            actor_id="test-admin",
        )

    _set_case_assignment(case_context, cohort_a_case.id, "team-a")
    _set_case_assignment(case_context, cohort_b_case.id, "team-a")

    _create_case_visibility_grant(
        case_context,
        "counselor",
        user_id,
        "team-a",
        cohort_id=case_context["cohort"],
    )

    try:
        visible = _visible_case_ids(case_context, user_id)

        assert cohort_a_case.id in visible
        assert cohort_b_case.id not in visible
    finally:
        with case_context["factory"].begin() as session:
            session.execute(
                delete(AccessGrant).where(AccessGrant.user_id == user_id)
            )
            session.execute(
                delete(UserIdentity).where(UserIdentity.id == user_id)
            )


def test_attendance_rate_is_persisted(event_context):
    from decimal import Decimal

    event = submit_event(
        event_context,
        1,
        "attendance-rate-event",
        kind="attendance_recorded",
        attendance_rate=87.5,
    )

    with event_context["factory"]() as session:
        stored = session.execute(
            select(LearningEventRevision).where(
                LearningEventRevision.id == event.id
            )
        ).scalar_one()

        assert stored.attendance_rate == Decimal("87.50")


@pytest.mark.parametrize(
    "rate",
    [True, -0.01, 100.01, 87.123, "87.5", float("nan")],
)
def test_rejects_invalid_attendance_rate(event_context, rate):
    with pytest.raises(ValueError):
        submit_event(
            event_context,
            1,
            "invalid-attendance-rate",
            kind="attendance_recorded",
            attendance_rate=rate,
        )


def test_duplicate_revision_with_changed_attendance_rate_is_rejected(event_context):
    timestamp = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)

    submit_event(
        event_context,
        1,
        "changed-attendance-rate-replay",
        occurred_at=timestamp,
        kind="attendance_recorded",
        attendance_rate=80,
    )

    with pytest.raises(LearningEventRevisionConflict):
        submit_event(
            event_context,
            1,
            "changed-attendance-rate-replay",
            occurred_at=timestamp,
            kind="attendance_recorded",
            attendance_rate=81,
        )

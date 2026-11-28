"""PostgreSQL HTTP integration tests for P1 case endpoints."""

import sqlalchemy as sa
from datetime import datetime, timezone
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.models.teams import Team
from backend.app.models.learners import Learner, Enrollment
from backend.app.models.access import UserIdentity, AccessGrant
from backend.app.models.cases import SupportCase, CaseEvent, FollowUp
from backend.app.models.signals import Signal
from backend.app.models.findings import Finding, FindingRevision, FindingMembership
from backend.app.models.proposals import Proposal, ProposalApproval, ProposalApprovalTarget
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


@pytest.fixture
def case_api_context():
    factory = get_session_factory()

    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    learner_id = uuid4()
    enrollment_id = uuid4()
    user_id = uuid4()

    issuer = "https://case-api-test.example"
    subject = f"case-api-{user_id}"

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="Case API Test Institution",
                code=f"CAT-{uuid4().hex[:10]}",
            )
        )
        session.flush()

        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Case API Test Program",
                code=f"CAP-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add(
            Cohort(
                id=cohort_id,
                institution_id=institution_id,
                program_id=program_id,
                name="API Test Cohort",
                academic_year="2026-2027",
                code=f"COH-{uuid4().hex[:8]}",
            )
        )

        session.add(
            Learner(
                id=learner_id,
                institution_id=institution_id,
            )
        )

        session.add(
            UserIdentity(
                id=user_id,
                issuer=issuer,
                subject=subject,
                status="active",
            )
        )
        session.flush()

        session.add(
            Enrollment(
                id=enrollment_id,
                institution_id=institution_id,
                learner_id=learner_id,
                program_id=program_id,
                cohort_id=cohort_id,
                start_at=datetime.now(timezone.utc),
            )
        )

        session.add(
            AccessGrant(
                institution_id=institution_id,
                user_id=user_id,
                program_id=program_id,
                role="counselor",
                status="active",
                revision=1,
            )
        )

        # This integration-test identity has separate program-owner
        # visibility and counselor case-work permissions.
        session.add(
            AccessGrant(
                institution_id=institution_id,
                user_id=user_id,
                program_id=program_id,
                role="program_owner",
                status="active",
                revision=1,
            )
        )

    principal = AuthenticatedPrincipal(
        user_id=user_id,
        issuer=issuer,
        subject=subject,
    )

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: principal

    context = {
        "institution_id": institution_id,
        "program_id": program_id,
        "cohort_id": cohort_id,
        "learner_id": learner_id,
        "enrollment_id": enrollment_id,
        "user_id": user_id,
        "user_id": user_id,
    }

    try:
        with TestClient(app) as client:
            yield client, context
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

        with factory.begin() as session:
            session.execute(
                sa.text("ALTER TABLE proposal_approval_targets DISABLE TRIGGER trg_proposal_approval_targets_immutable")
            )
            session.execute(
                sa.text("ALTER TABLE proposal_approvals DISABLE TRIGGER trg_proposal_approvals_immutable")
            )
            session.execute(
                sa.text("ALTER TABLE finding_memberships DISABLE TRIGGER trg_finding_memberships_immutable")
            )
            session.execute(
                delete(OutcomeObservation).where(
                    OutcomeObservation.institution_id == institution_id
                )
            )
            session.execute(
                delete(Intervention).where(
                    Intervention.institution_id == institution_id
                )
            )
            session.execute(
                delete(ProposalApprovalTarget).where(
                    ProposalApprovalTarget.institution_id == institution_id
                )
            )
            session.execute(
                delete(ProposalApproval).where(
                    ProposalApproval.institution_id == institution_id
                )
            )
            session.execute(
                delete(Proposal).where(
                    Proposal.institution_id == institution_id
                )
            )
            session.execute(
                delete(CaseEvent).where(
                    CaseEvent.institution_id == institution_id
                )
            )
            session.execute(
                delete(FollowUp).where(
                    FollowUp.institution_id == institution_id
                )
            )
            session.execute(
                delete(SupportCase).where(
                    SupportCase.institution_id == institution_id
                )
            )
            session.execute(
                delete(AccessGrant).where(
                    AccessGrant.institution_id == institution_id
                )
            )
            session.execute(
                delete(Team).where(
                    Team.institution_id == institution_id
                )
            )
            session.execute(
                delete(FindingMembership).where(
                    FindingMembership.institution_id == institution_id
                )
            )
            session.execute(
                sa.text("ALTER TABLE finding_memberships ENABLE TRIGGER trg_finding_memberships_immutable")
            )
            session.execute(
                sa.text("ALTER TABLE proposal_approvals ENABLE TRIGGER trg_proposal_approvals_immutable")
            )
            session.execute(
                sa.text("ALTER TABLE proposal_approval_targets ENABLE TRIGGER trg_proposal_approval_targets_immutable")
            )
            session.execute(
                delete(FindingRevision).where(
                    FindingRevision.institution_id == institution_id
                )
            )
            session.execute(
                delete(Finding).where(
                    Finding.institution_id == institution_id
                )
            )
            session.execute(
                delete(Signal).where(
                    Signal.institution_id == institution_id
                )
            )
            session.execute(
                delete(Enrollment).where(
                    Enrollment.institution_id == institution_id
                )
            )
            session.execute(
                delete(Learner).where(
                    Learner.institution_id == institution_id
                )
            )
            session.execute(
                delete(Cohort).where(
                    Cohort.institution_id == institution_id
                )
            )
            session.execute(
                delete(Program).where(
                    Program.institution_id == institution_id
                )
            )
            session.execute(
                delete(Institution).where(
                    Institution.id == institution_id
                )
            )
            session.execute(
                delete(UserIdentity).where(
                    UserIdentity.id == user_id
                )
            )


def test_case_api_create_list_assign_start_and_follow_up(case_api_context):
    client, context = case_api_context

    payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "enrollment_id": str(context["enrollment_id"]),
        "concern": "Attendance concern",
    }

    create_request_id = "11111111-1111-4111-8111-111111111111"
    created = client.post(
        "/api/v1/cases", json=payload,
        headers={
            "Idempotency-Key": "test-create-attendance-001",
            "X-Request-ID": create_request_id,
        },
    )

    assert created.status_code == 201, created.text
    case = created.json()

    replay = client.post(
        "/api/v1/cases", json=payload,
        headers={"Idempotency-Key": "test-create-attendance-001"},
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == case["id"]
    assert replay.headers.get("Idempotency-Replayed") == "true"
    assert case["status"] == "new"
    assert case["revision"] == 1
    assert created.headers.get("X-Request-ID") == create_request_id

    factory = get_session_factory()
    with factory() as audit_session:
        created_event = audit_session.query(CaseEvent).filter(
            CaseEvent.case_id == UUID(case["id"]),
            CaseEvent.event_type == "case_created",
        ).one()
        assert created_event.event_data["correlation_id"] == create_request_id

    case_id = case["id"]

    listed = client.get(
        "/api/v1/cases",
        params={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "cohort_id": str(context["cohort_id"]),
        },
    )

    assert listed.status_code == 200, listed.text
    assert listed.json()["count"] == 1
    assert listed.json()["items"][0]["id"] == case_id
    assert listed.json()["scope_rechecked"] is True

    wrong_cohort = client.get(
        "/api/v1/cases",
        params={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "cohort_id": str(uuid4()),
        },
    )
    assert wrong_cohort.status_code == 200, wrong_cohort.text
    assert wrong_cohort.json()["count"] == 0

    action_url = f"/api/v1/cases/{case_id}/actions"

    assign_request_id = "22222222-2222-4222-8222-222222222222"
    assigned = client.post(
        action_url,
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 1,
            "action": "assign",
            "assignee_id": str(context["user_id"]),
        },
        headers={
            "Idempotency-Key": "test-assign-attendance-001",
            "X-Request-ID": assign_request_id,
        },
    )

    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["status"] == "assigned"
    assert assigned.json()["revision"] == 2
    with factory() as audit_session:
        assigned_event = audit_session.query(CaseEvent).filter(
            CaseEvent.case_id == UUID(case_id),
            CaseEvent.event_type == "assign",
        ).one()
        assert assigned_event.event_data["correlation_id"] == assign_request_id

    stale = client.post(
        action_url,
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 1,
            "action": "start",
        },
        headers={"Idempotency-Key": "test-stale-start-attendance-001"},
    )

    assert stale.status_code == 409

    started = client.post(
        action_url,
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 2,
            "action": "start",
        },
        headers={"Idempotency-Key": "test-start-attendance-001"},
    )

    assert started.status_code == 200, started.text
    assert started.json()["status"] == "in_progress"
    assert started.json()["revision"] == 3

    followup_request_id = "33333333-3333-4333-8333-333333333333"
    follow_up = client.post(
        action_url,
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 3,
            "action": "follow_up",
            "follow_up_title": "Contact learner",
            "follow_up_owner_id": "follow-up-owner-1",
            "follow_up_due_at": "2026-12-01T10:00:00+00:00",
        },
        headers={
            "Idempotency-Key": "test-followup-attendance-001",
            "X-Request-ID": followup_request_id,
        },
    )

    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["status"] == "open"
    assert follow_up.json()["revision"] == 1
    assert follow_up.json()["follow_up_id"]
    with factory() as audit_session:
        scheduled_event = audit_session.query(CaseEvent).filter(
            CaseEvent.case_id == UUID(case_id),
            CaseEvent.event_type == "follow_up_scheduled",
        ).one()
        assert scheduled_event.event_data["correlation_id"] == followup_request_id

    follow_up_id = follow_up.json()["follow_up_id"]
    follow_up_url = f"/api/v1/follow-ups/{follow_up_id}"
    follow_up_params = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
    }

    listed_follow_ups = client.get(
        f"/api/v1/cases/{case_id}/follow-ups",
        params={"institution_id": str(context["institution_id"])},
    )
    assert listed_follow_ups.status_code == 200, listed_follow_ups.text
    assert listed_follow_ups.json()["count"] == 1
    assert listed_follow_ups.json()["items"][0]["id"] == follow_up_id

    updated_follow_up = client.patch(
        follow_up_url,
        json={
            **follow_up_params,
            "expected_revision": 1,
            "status": "in_progress",
        },
        headers={"Idempotency-Key": "test-followup-update-attendance-001"},
    )
    assert updated_follow_up.status_code == 200, updated_follow_up.text
    assert updated_follow_up.json()["status"] == "in_progress"
    assert updated_follow_up.json()["revision"] == 2
    assert updated_follow_up.json()["owner_id"] == "follow-up-owner-1"
    assert updated_follow_up.json()["due_at"].startswith("2026-12-01T10:00:00")

    cleared_follow_up = client.patch(
        follow_up_url,
        json={
            **follow_up_params,
            "expected_revision": 2,
            "status": "in_progress",
            "owner_id": None,
            "due_at": None,
        },
        headers={"Idempotency-Key": "test-followup-clear-fields-001"},
    )
    assert cleared_follow_up.status_code == 200, cleared_follow_up.text
    assert cleared_follow_up.json()["owner_id"] is None
    assert cleared_follow_up.json()["due_at"] is None
    assert cleared_follow_up.json()["revision"] == 3

    stale_follow_up = client.patch(
        follow_up_url,
        json={
            **follow_up_params,
            "expected_revision": 1,
            "status": "completed",
        },
        headers={"Idempotency-Key": "test-followup-stale-attendance-001"},
    )
    assert stale_follow_up.status_code == 409, stale_follow_up.text


def test_duplicate_active_case_returns_conflict(case_api_context):
    client, context = case_api_context

    payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "enrollment_id": str(context["enrollment_id"]),
        "concern": "Duplicate concern",
    }

    first = client.post(
        "/api/v1/cases", json=payload,
        headers={"Idempotency-Key": "test-duplicate-first-001"},
    )
    second = client.post(
        "/api/v1/cases", json=payload,
        headers={"Idempotency-Key": "test-duplicate-second-001"},
    )

    assert first.status_code == 201, first.text
    assert second.status_code == 409, second.text


def test_case_api_cursor_pagination(case_api_context):
    client, context = case_api_context

    base_payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "enrollment_id": str(context["enrollment_id"]),
    }

    created_ids = []
    for index in range(3):
        response = client.post(
            "/api/v1/cases",
            json={**base_payload, "concern": f"Pagination concern {index}"},
            headers={"Idempotency-Key": f"pagination-create-{index}"},
        )
        assert response.status_code == 201, response.text
        created_ids.append(response.json()["id"])

    params = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "limit": 2,
    }

    first_page = client.get("/api/v1/cases", params=params)
    assert first_page.status_code == 200, first_page.text
    first_data = first_page.json()
    assert first_data["count"] == 2
    assert first_data["next_cursor"]

    second_page = client.get(
        "/api/v1/cases",
        params={**params, "cursor": first_data["next_cursor"]},
    )
    assert second_page.status_code == 200, second_page.text
    second_data = second_page.json()
    assert second_data["count"] == 1
    assert second_data["next_cursor"] is None

    first_ids = [item["id"] for item in first_data["items"]]
    second_ids = [item["id"] for item in second_data["items"]]
    assert len(set(first_ids + second_ids)) == 3
    assert set(first_ids + second_ids) == set(created_ids)

    invalid_cursor = client.get(
        "/api/v1/cases",
        params={**params, "cursor": "not-a-valid-cursor"},
    )
    assert invalid_cursor.status_code == 400



def test_operations_workspace_read_apis(case_api_context):
    client, context = case_api_context
    factory = get_session_factory()

    signal_id = uuid4()
    with factory.begin() as session:
        session.add(
            Signal(
                id=signal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                enrollment_id=context["enrollment_id"],
                cohort_id=None,
                concern="Low engagement",
                measured_at=datetime.now(timezone.utc),
                coverage_status="complete",
                evidence_references=[{"source": "test"}],
                policy_revision=1,
                source_watermark="test-watermark",
            )
        )

    params = {"institution_id": str(context["institution_id"])}

    learners = client.get("/api/v1/learners", params=params)
    assert learners.status_code == 200, learners.text
    assert learners.json()["count"] == 1
    assert learners.json()["items"][0]["learner_id"] == str(context["learner_id"])

    exported = client.get("/api/v1/learners/export", params=params)
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"].startswith("text/csv")
    assert exported.headers["x-export-count"] == "1"
    assert exported.headers["x-scope-rechecked"] == "true"
    export_lines = exported.text.strip().splitlines()
    assert len(export_lines) == 2
    assert str(context["learner_id"]) in export_lines[1]
    assert export_lines[0].split(",") == [
        "learner_id",
        "learner_status",
        "enrollment_id",
        "program_id",
        "cohort_id",
        "enrollment_status",
        "start_at",
        "end_at",
        "enrollment_revision",
    ]
    assert "contact" not in exported.text.lower()
    assert "notes" not in exported.text.lower()
    assert len(export_lines[1].split(",")) == 9

    empty_export = client.get(
        "/api/v1/learners/export",
        params={**params, "program_id": str(uuid4())},
    )
    assert empty_export.status_code == 200, empty_export.text
    assert empty_export.headers["x-export-count"] == "0"
    assert len(empty_export.text.strip().splitlines()) == 1

    profile = client.get(
        f"/api/v1/learners/{context['learner_id']}",
        params=params,
    )
    assert profile.status_code == 200, profile.text
    assert profile.json()["learner"]["id"] == str(context["learner_id"])
    assert len(profile.json()["enrollments"]) == 1
    assert len(profile.json()["signals"]) == 1

    findings = client.get("/api/v1/findings", params=params)
    assert findings.status_code == 200, findings.text
    assert findings.json()["count"] == 1
    assert findings.json()["items"][0]["id"] == str(signal_id)

    scoped_params = {
        **params,
        "program_id": str(context["program_id"]),
        "cohort_id": str(context["cohort_id"]),
    }
    summary = client.get(
        "/api/v1/operations/summary",
        params=scoped_params,
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["learners"] == 1
    assert summary.json()["active_enrollments"] == 1
    assert summary.json()["signals"] == 1
    assert summary.json()["open_cases"] == 0
    assert summary.json()["open_follow_ups"] == 0
    assert summary.json()["scope_rechecked"] is True

    wrong_program = client.get(
        "/api/v1/operations/summary",
        params={**params, "program_id": str(uuid4())},
    )
    assert wrong_program.status_code == 200, wrong_program.text

    wrong_cohort = client.get(
        "/api/v1/operations/summary",
        params={
            **params,
            "program_id": str(context["program_id"]),
            "cohort_id": str(uuid4()),
        },
    )
    assert wrong_cohort.status_code == 200, wrong_cohort.text

    for result in (wrong_program, wrong_cohort):
        for field in (
            "learners",
            "active_enrollments",
            "signals",
            "open_cases",
            "open_follow_ups",
        ):
            assert result.json()[field] == 0, (field, result.json())


def test_request_id_is_present_on_success_and_error_responses(case_api_context):
    from uuid import UUID

    client, _context = case_api_context

    health = client.get("/health")
    assert health.status_code == 200
    generated_id = health.headers.get("X-Request-ID")
    assert generated_id
    UUID(generated_id)

    supplied_id = "12345678-1234-5678-1234-567812345678"
    supplied = client.get(
        "/health",
        headers={"X-Request-ID": supplied_id},
    )
    assert supplied.status_code == 200
    assert supplied.headers.get("X-Request-ID") == supplied_id

    missing = client.get("/this-route-does-not-exist")
    assert missing.status_code == 404
    error_request_id = missing.headers.get("X-Request-ID")
    assert error_request_id
    UUID(error_request_id)


def test_case_creation_rechecks_revoked_access_before_idempotent_replay(
    case_api_context,
):
    client, context = case_api_context
    factory = get_session_factory()

    payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "enrollment_id": str(context["enrollment_id"]),
        "concern": "Revoked access regression",
    }
    headers = {"Idempotency-Key": "revoked-access-replay-test"}

    created = client.post("/api/v1/cases", json=payload, headers=headers)
    assert created.status_code == 201, created.text

    with factory.begin() as session:
        grants = session.query(AccessGrant).filter(
            AccessGrant.institution_id == context["institution_id"],
            AccessGrant.user_id == context["user_id"],
            AccessGrant.status == "active",
        ).all()

        assert len(grants) == 2

        for grant in grants:
            grant.status = "revoked"
            grant.revoked_at = datetime.now(timezone.utc)
            grant.revision += 1

    replay = client.post("/api/v1/cases", json=payload, headers=headers)
    assert replay.status_code == 404, replay.text

    new_request = client.post(
        "/api/v1/cases",
        json={**payload, "concern": "Revoked access new request"},
        headers={"Idempotency-Key": "revoked-access-new-request"},
    )
    assert new_request.status_code == 404, new_request.text



def test_finding_members_returns_revision_members_with_current_scope(
    case_api_context,
):
    client, context = case_api_context
    factory = get_session_factory()

    finding_id = uuid4()
    signal_id = uuid4()
    measured_at = datetime.now(timezone.utc)
    snapshot_at = datetime.now(timezone.utc)

    with factory.begin() as session:
        session.add(
            Signal(
                id=signal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                enrollment_id=context["enrollment_id"],
                cohort_id=None,
                concern="Low engagement",
                measured_at=measured_at,
                coverage_status="complete",
                evidence_references=[{"source": "test"}],
                policy_revision=1,
                source_watermark="finding-test-watermark",
            )
        )
        session.flush()

        session.add(
            Finding(
                id=finding_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
            )
        )
        session.flush()

        session.add(
            FindingRevision(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                revision=1,
                scope_type="program",
                cohort_id=None,
                triggering_signal_id=signal_id,
                snapshot_at=snapshot_at,
                evidence_links=[{"source": "test"}],
            )
        )
        session.flush()

        session.add(
            FindingMembership(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                finding_revision=1,
                enrollment_id=context["enrollment_id"],
            )
        )

    response = client.get(
        f"/api/v1/findings/{finding_id}/members",
        params={
            "institution_id": str(context["institution_id"]),
            "revision": 1,
        },
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["finding_id"] == str(finding_id)
    assert data["revision"] == 1
    assert data["program_id"] == str(context["program_id"])
    assert data["scope_type"] == "program"
    assert data["triggering_signal_id"] == str(signal_id)
    assert data["evidence_freshness"]["coverage_status"] == "complete"
    assert (
        data["evidence_freshness"]["source_watermark"]
        == "finding-test-watermark"
    )
    assert data["evidence_freshness"]["freshness_policy"] == "not_configured"
    assert data["visible_count"] == 1
    assert data["visibility_reduced"] is False
    assert data["scope_rechecked"] is True
    assert len(data["members"]) == 1
    assert data["members"][0]["enrollment_id"] == str(context["enrollment_id"])
    assert data["members"][0]["learner_id"] == str(context["learner_id"])
    assert data["members"][0]["existing_cases"] == []


def test_program_finding_members_respects_cohort_limited_access(
    case_api_context,
):
    client, context = case_api_context
    factory = get_session_factory()

    finding_id = uuid4()
    signal_id = uuid4()
    second_cohort_id = uuid4()
    second_learner_id = uuid4()
    second_enrollment_id = uuid4()

    with factory.begin() as session:
        second_cohort = Cohort(
            id=second_cohort_id,
            institution_id=context["institution_id"],
            program_id=context["program_id"],
            name="Restricted Test Cohort",
            academic_year="2026-2027",
            code=f"RCOH-{uuid4().hex[:8]}",
        )
        session.add(second_cohort)
        session.flush()

        session.add(
            Learner(
                id=second_learner_id,
                institution_id=context["institution_id"],
            )
        )
        session.flush()

        session.add(
            Enrollment(
                id=second_enrollment_id,
                institution_id=context["institution_id"],
                learner_id=second_learner_id,
                program_id=context["program_id"],
                cohort_id=second_cohort_id,
                start_at=datetime.now(timezone.utc),
            )
        )

        program_owner_grant = session.query(AccessGrant).filter(
            AccessGrant.institution_id == context["institution_id"],
            AccessGrant.user_id == context["user_id"],
            AccessGrant.role == "program_owner",
            AccessGrant.status == "active",
        ).one()
        program_owner_grant.cohort_id = context["cohort_id"]
        program_owner_grant.revision += 1

        session.add(
            Signal(
                id=signal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                enrollment_id=context["enrollment_id"],
                cohort_id=None,
                concern="Low engagement",
                measured_at=datetime.now(timezone.utc),
                coverage_status="complete",
                evidence_references=[{"source": "cohort-isolation-test"}],
                policy_revision=1,
                source_watermark="cohort-isolation-watermark",
            )
        )
        session.flush()

        session.add(
            Finding(
                id=finding_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
            )
        )
        session.flush()

        session.add(
            FindingRevision(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                revision=1,
                scope_type="program",
                cohort_id=None,
                triggering_signal_id=signal_id,
                snapshot_at=datetime.now(timezone.utc),
                evidence_links=[],
            )
        )
        session.flush()

        session.add_all([
            FindingMembership(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                finding_revision=1,
                enrollment_id=context["enrollment_id"],
            ),
            FindingMembership(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                finding_revision=1,
                enrollment_id=second_enrollment_id,
            ),
        ])

    response = client.get(
        f"/api/v1/findings/{finding_id}/members",
        params={
            "institution_id": str(context["institution_id"]),
            "revision": 1,
        },
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["scope_type"] == "program"
    assert data["visible_count"] == 1
    assert data["visibility_reduced"] is True
    assert len(data["members"]) == 1
    assert data["members"][0]["enrollment_id"] == str(
        context["enrollment_id"]
    )
    assert data["members"][0]["learner_id"] == str(context["learner_id"])
    assert second_enrollment_id not in {
        UUID(member["enrollment_id"]) for member in data["members"]
    }


def _create_cohort_proposal(context):
    factory = get_session_factory()
    finding_id = uuid4()
    proposal_id = uuid4()
    now = datetime.now(timezone.utc)
    content = {"action": "review_cohort", "reason": "attendance_pattern"}
    content_hash = hashlib.sha256(
        json.dumps(
            content,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()

    with factory.begin() as session:
        session.add(
            AccessGrant(
                institution_id=context["institution_id"],
                user_id=context["user_id"],
                program_id=context["program_id"],
                cohort_id=context["cohort_id"],
                role="program_owner",
                status="active",
                revision=1,
            )
        )
        session.flush()

        signal = Signal(
            institution_id=context["institution_id"],
            program_id=context["program_id"],
            enrollment_id=context["enrollment_id"],
            concern="Attendance concern",
            measured_at=now,
            coverage_status="complete",
            evidence_references=[],
            policy_revision=1,
            source_watermark="test-watermark",
        )
        session.add(signal)
        session.flush()

        session.add(
            Finding(
                id=finding_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
            )
        )
        session.flush()

        session.add(
            FindingRevision(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                revision=1,
                scope_type="cohort",
                cohort_id=context["cohort_id"],
                triggering_signal_id=signal.id,
                snapshot_at=now,
                evidence_links=[],
            )
        )
        session.flush()

        session.add(
            FindingMembership(
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                finding_id=finding_id,
                finding_revision=1,
                enrollment_id=context["enrollment_id"],
            )
        )

        session.add(
            Proposal(
                id=proposal_id,
                institution_id=context["institution_id"],
                program_id=context["program_id"],
                kind="cohort_review",
                revision=1,
                status="draft",
                content=content,
                content_hash=content_hash,
                finding_id=finding_id,
                finding_revision=1,
                configuration_revision=1,
                created_by=context["user_id"],
            )
        )

    return proposal_id


def test_proposal_approval_persists_exact_targets_and_replays(case_api_context):
    client, context = case_api_context
    proposal_id = _create_cohort_proposal(context)

    payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "expected_revision": 1,
        "selected_target_ids": [str(context["enrollment_id"])],
    }
    headers = {"Idempotency-Key": "proposal-approval-success-001"}

    approved = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        json=payload,
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    result = approved.json()
    assert result["status"] == "approved"
    assert result["proposal_revision"] == 1
    assert result["selected_target_ids"] == [str(context["enrollment_id"])]

    replay = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        json=payload,
        headers=headers,
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["approval_id"] == result["approval_id"]
    assert replay.headers.get("Idempotency-Replayed") == "true"

    factory = get_session_factory()
    with factory() as session:
        approval = session.query(ProposalApproval).filter_by(
            id=UUID(result["approval_id"])
        ).one()
        targets = session.query(ProposalApprovalTarget).filter_by(
            approval_id=approval.id
        ).all()
        assert approval.proposal_revision == 1
        assert approval.finding_revision == 1
        assert len(targets) == 1
        assert targets[0].enrollment_id == context["enrollment_id"]


def test_proposal_approval_rejects_stale_revision(case_api_context):
    client, context = case_api_context
    proposal_id = _create_cohort_proposal(context)

    response = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 2,
            "selected_target_ids": [str(context["enrollment_id"])],
        },
        headers={"Idempotency-Key": "proposal-approval-stale-001"},
    )

    assert response.status_code == 409
    assert "revision" in response.text.lower()


def test_proposal_approval_rejects_duplicate_targets(case_api_context):
    client, context = case_api_context
    proposal_id = _create_cohort_proposal(context)
    enrollment_id = str(context["enrollment_id"])

    response = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 1,
            "selected_target_ids": [enrollment_id, enrollment_id],
        },
        headers={"Idempotency-Key": "proposal-approval-duplicate-001"},
    )

    assert response.status_code == 422


def test_finding_and_approval_records_are_database_immutable(case_api_context):
    client, context = case_api_context
    proposal_id = _create_cohort_proposal(context)

    response = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 1,
            "selected_target_ids": [str(context["enrollment_id"])],
        },
        headers={"Idempotency-Key": "immutable-record-test-001"},
    )
    assert response.status_code == 200, response.text
    approval_id = UUID(response.json()["approval_id"])

    operations = [
        (
            "UPDATE finding_memberships SET created_at = created_at "
            "WHERE institution_id = :institution_id AND finding_id = :finding_id"
        ),
        (
            "DELETE FROM finding_memberships "
            "WHERE institution_id = :institution_id AND finding_id = :finding_id"
        ),
        (
            "UPDATE proposal_approvals SET approved_at = approved_at "
            "WHERE id = :approval_id"
        ),
        (
            "DELETE FROM proposal_approvals WHERE id = :approval_id"
        ),
        (
            "UPDATE proposal_approval_targets SET created_at = created_at "
            "WHERE approval_id = :approval_id"
        ),
        (
            "DELETE FROM proposal_approval_targets WHERE approval_id = :approval_id"
        ),
    ]

    parameters = {
        "institution_id": str(context["institution_id"]),
        "finding_id": str(
            client.get("/api/v1/findings").json()[0]["id"]
        ) if False else None,
        "approval_id": str(approval_id),
    }

    factory = get_session_factory()
    with factory() as session:
        membership = session.execute(
            sa.text(
                "SELECT finding_id FROM finding_memberships "
                "WHERE institution_id = :institution_id "
                "AND enrollment_id = :enrollment_id"
            ),
            {
                "institution_id": str(context["institution_id"]),
                "enrollment_id": str(context["enrollment_id"]),
            },
        ).scalar_one()
        parameters["finding_id"] = str(membership)

        for statement in operations:
            with pytest.raises(sa.exc.DBAPIError):
                with session.begin_nested():
                    session.execute(sa.text(statement), parameters)


def test_intervention_and_outcome_observation_flow(case_api_context):
    client, context = case_api_context
    proposal_id = _create_cohort_proposal(context)

    approved = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "expected_revision": 1,
            "selected_target_ids": [str(context["enrollment_id"])],
        },
        headers={"Idempotency-Key": "outcome-flow-approval-001"},
    )
    assert approved.status_code == 200, approved.text

    intervention_payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "approval_id": approved.json()["approval_id"],
        "enrollment_id": str(context["enrollment_id"]),
        "intervention_type": "academic_follow_up",
        "consent_status": "granted",
        "consent_evidence": {"source": "test_fixture", "recorded": True},
    }
    intervention = client.post(
        "/api/v1/interventions",
        json=intervention_payload,
        headers={"Idempotency-Key": "outcome-flow-intervention-001"},
    )
    assert intervention.status_code == 201, intervention.text
    intervention_id = intervention.json()["id"]

    replay = client.post(
        "/api/v1/interventions",
        json=intervention_payload,
        headers={"Idempotency-Key": "outcome-flow-intervention-001"},
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == intervention_id
    assert replay.headers.get("Idempotency-Replayed") == "true"

    factory = get_session_factory()
    with factory.begin() as session:
        session.query(Intervention).filter_by(
            id=UUID(intervention_id)
        ).update({"delivery_status": "delivered"})

    observation_payload = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "observation_type": "attendance_improvement",
        "window_start": "2026-11-01T00:00:00+00:00",
        "window_end": "2026-11-20T23:59:59+00:00",
        "coverage_status": "partial",
        "eligible_event_count": 10,
        "qualifying_event_count": 7,
        "measured_value": {"attendance_rate": 0.7},
        "evidence": {"source": "synthetic_test_data"},
    }
    observed = client.post(
        f"/api/v1/interventions/{intervention_id}/observations",
        json=observation_payload,
        headers={"Idempotency-Key": "outcome-flow-observation-001"},
    )
    assert observed.status_code == 201, observed.text

    observation_replay = client.post(
        f"/api/v1/interventions/{intervention_id}/observations",
        json=observation_payload,
        headers={"Idempotency-Key": "outcome-flow-observation-001"},
    )
    assert observation_replay.status_code == 201, observation_replay.text
    assert observation_replay.json()["id"] == observed.json()["id"]
    assert observation_replay.headers.get("Idempotency-Replayed") == "true"

    report = client.get(
        "/api/v1/outcomes",
        params={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "cohort_id": str(context["cohort_id"]),
            "action": "academic_follow_up",
        },
    )
    assert report.status_code == 200, report.text
    result = report.json()
    assert result["eligible_denominator"] == 10
    assert result["qualifying_count"] == 7
    assert result["coverage_gaps"] == 1
    assert result["measured_count"] == 1


def test_workspace_context_returns_only_granted_academic_scopes(case_api_context):
    client, context = case_api_context

    response = client.get("/api/v1/context")

    assert response.status_code == 200
    payload = response.json()

    assert len(payload["institutions"]) == 1
    institution = payload["institutions"][0]
    assert institution["id"] == str(context["institution_id"])

    assert len(institution["programs"]) == 1
    program = institution["programs"][0]
    assert program["id"] == str(context["program_id"])

    assert len(program["cohorts"]) == 1
    assert program["cohorts"][0]["id"] == str(context["cohort_id"])


def test_case_api_list_enforces_institution_and_team_scope(case_api_context):
    client, context = case_api_context
    factory = get_session_factory()

    institution_id = context["institution_id"]
    program_id = context["program_id"]
    user_id = context["user_id"]

    other_institution_id = uuid4()
    other_program_id = uuid4()
    other_cohort_id = uuid4()
    other_learner_id = uuid4()
    other_enrollment_id = uuid4()

    team_b_learner_id = uuid4()
    team_b_enrollment_id = uuid4()

    case_a_id = uuid4()
    case_b_id = uuid4()
    other_case_id = uuid4()

    try:
        with factory.begin() as session:
            session.add_all([
                Team(
                    institution_id=institution_id,
                    program_id=program_id,
                    id="team-a",
                    name="Team A",
                ),
                Team(
                    institution_id=institution_id,
                    program_id=program_id,
                    id="team-b",
                    name="Team B",
                ),
                Institution(
                    id=other_institution_id,
                    name="Other API Test Institution",
                    code=f"OAT-{uuid4().hex[:10]}",
                ),
                Learner(
                    id=team_b_learner_id,
                    institution_id=institution_id,
                ),
            ])
            session.flush()

            session.add(
                Enrollment(
                    id=team_b_enrollment_id,
                    institution_id=institution_id,
                    learner_id=team_b_learner_id,
                    program_id=program_id,
                    cohort_id=context["cohort_id"],
                    start_at=datetime.now(timezone.utc),
                )
            )

            session.add(
                Program(
                    id=other_program_id,
                    institution_id=other_institution_id,
                    name="Other API Test Program",
                    code=f"OAP-{uuid4().hex[:8]}",
                )
            )
            session.flush()

            session.add_all([
                Cohort(
                    id=other_cohort_id,
                    institution_id=other_institution_id,
                    program_id=other_program_id,
                    name="Other API Test Cohort",
                    academic_year="2026-2027",
                    code=f"OCH-{uuid4().hex[:8]}",
                ),
                Learner(
                    id=other_learner_id,
                    institution_id=other_institution_id,
                ),
            ])
            session.flush()

            session.add(
                Enrollment(
                    id=other_enrollment_id,
                    institution_id=other_institution_id,
                    learner_id=other_learner_id,
                    program_id=other_program_id,
                    cohort_id=other_cohort_id,
                    start_at=datetime.now(timezone.utc),
                )
            )
            session.flush()

            session.execute(
                sa.update(AccessGrant)
                .where(
                    AccessGrant.institution_id == institution_id,
                    AccessGrant.user_id == user_id,
                )
                .values(team_id="team-a")
            )

            session.add_all([
                SupportCase(
                    id=case_a_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    enrollment_id=context["enrollment_id"],
                    team_id="team-a",
                    concern="Team A visibility test",
                    status="new",
                ),
                SupportCase(
                    id=case_b_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    enrollment_id=team_b_enrollment_id,
                    team_id="team-b",
                    concern="Team B visibility test",
                    status="new",
                ),
                SupportCase(
                    id=other_case_id,
                    institution_id=other_institution_id,
                    program_id=other_program_id,
                    enrollment_id=other_enrollment_id,
                    concern="Other institution visibility test",
                    status="new",
                ),
            ])

        params = {
            "institution_id": str(institution_id),
            "program_id": str(program_id),
        }

        # Case API: only the actor's team case is visible.
        cases = client.get("/api/v1/cases", params=params)
        assert cases.status_code == 200, cases.text
        visible_case_ids = {item["id"] for item in cases.json()["items"]}
        assert str(case_a_id) in visible_case_ids
        assert str(case_b_id) not in visible_case_ids
        assert str(other_case_id) not in visible_case_ids
        assert cases.json()["scope_rechecked"] is True

        # Learner list: the Team B-only learner is not exposed.
        learners = client.get("/api/v1/learners", params=params)
        assert learners.status_code == 200, learners.text
        learner_ids = {
            item["learner_id"] for item in learners.json()["items"]
        }
        assert learner_ids == {str(context["learner_id"])}
        assert str(team_b_learner_id) not in learner_ids
        assert str(other_learner_id) not in learner_ids

        # CSV export: only the visible learner is exported.
        exported = client.get("/api/v1/learners/export", params=params)
        assert exported.status_code == 200, exported.text
        assert exported.headers["x-export-count"] == "1"
        assert str(context["learner_id"]) in exported.text
        assert str(team_b_learner_id) not in exported.text
        assert str(other_learner_id) not in exported.text

        # Learner profile: Team B-only and other-institution profiles are denied.
        team_b_profile = client.get(
            f"/api/v1/learners/{team_b_learner_id}",
            params={"institution_id": str(institution_id)},
        )
        assert team_b_profile.status_code == 404, team_b_profile.text

        other_profile = client.get(
            f"/api/v1/learners/{other_learner_id}",
            params={"institution_id": str(institution_id)},
        )
        assert other_profile.status_code == 404, other_profile.text

        # Operations summary uses the same enrollment visibility boundary.
        summary = client.get(
            "/api/v1/operations/summary",
            params=params,
        )
        assert summary.status_code == 200, summary.text
        assert summary.json()["learners"] == 1
        assert summary.json()["active_enrollments"] == 1
        assert summary.json()["scope_rechecked"] is True

        # A different institution cannot be selected by this principal.
        other_institution_response = client.get(
            "/api/v1/cases",
            params={"institution_id": str(other_institution_id)},
        )
        assert other_institution_response.status_code == 404

        other_learners_response = client.get(
            "/api/v1/learners",
            params={"institution_id": str(other_institution_id)},
        )
        assert other_learners_response.status_code == 404

    finally:
        with factory.begin() as session:
            session.execute(
                delete(SupportCase).where(
                    SupportCase.id.in_([case_a_id, case_b_id, other_case_id])
                )
            )
            session.execute(
                sa.update(AccessGrant)
                .where(
                    AccessGrant.institution_id == institution_id,
                    AccessGrant.user_id == user_id,
                )
                .values(team_id=None)
            )
            session.execute(
                delete(Team).where(
                    Team.institution_id == institution_id,
                    Team.id.in_(["team-a", "team-b"]),
                )
            )
            session.execute(
                delete(Enrollment).where(
                    Enrollment.id.in_([
                        team_b_enrollment_id,
                        other_enrollment_id,
                    ])
                )
            )
            session.execute(
                delete(Learner).where(
                    Learner.id.in_([
                        team_b_learner_id,
                        other_learner_id,
                    ])
                )
            )
            session.execute(
                delete(Cohort).where(Cohort.id == other_cohort_id)
            )
            session.execute(
                delete(Program).where(Program.id == other_program_id)
            )
            session.execute(
                delete(Institution).where(
                    Institution.id == other_institution_id
                )
            )


def test_concurrent_case_action_api_allows_only_one_revision_winner(
    case_api_context,
):
    client, context = case_api_context

    created = client.post(
        "/api/v1/cases",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "enrollment_id": str(context["enrollment_id"]),
            "concern": "Concurrent case action revision test",
        },
        headers={"Idempotency-Key": "concurrent-case-create-001"},
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]

    action_url = f"/api/v1/cases/{case_id}/actions"
    barrier = Barrier(2)

    def submit_assign(index):
        barrier.wait(timeout=10)
        return client.post(
            action_url,
            json={
                "institution_id": str(context["institution_id"]),
                "program_id": str(context["program_id"]),
                "expected_revision": 1,
                "action": "assign",
                "assignee_id": str(context["user_id"]),
            },
            headers={
                "Idempotency-Key": f"concurrent-case-assign-{index}",
                "X-Request-ID": str(uuid4()),
            },
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(submit_assign, 1),
            executor.submit(submit_assign, 2),
        ]
        responses = [future.result(timeout=30) for future in futures]

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [200, 409], [
        (response.status_code, response.text) for response in responses
    ]

    with get_session_factory()() as session:
        case = session.get(SupportCase, UUID(case_id))
        assert case is not None
        assert case.status == "assigned"
        assert case.revision == 2

        assign_events = session.query(CaseEvent).filter(
            CaseEvent.case_id == UUID(case_id),
            CaseEvent.event_type == "assign",
        ).all()
        assert len(assign_events) == 1
        assert assign_events[0].revision == 2

"""Authenticated integration tests for learner CSV preview."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import delete

from backend.main import app
from backend.app.api import v1 as api_v1
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.models.access import UserIdentity, AccessGrant
from backend.app.models.learning_events import Connector
from backend.app.models.learners import Learner, Enrollment, LearnerSourceAlias
from backend.app.models.cases import SupportCase, CaseEvent, FollowUp
from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


@pytest.fixture
def import_api_context():
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    user_id = uuid4()
    grant_id = uuid4()
    connector_key = f"api-csv-{uuid4().hex[:8]}"
    issuer = "https://csv-api-test.example"
    subject = f"csv-api-{user_id}"

    with factory.begin() as session:
        session.add(Institution(
            id=institution_id,
            name="CSV API Test Institution",
            code=f"CAI-{uuid4().hex[:8]}",
        ))
        session.flush()

        session.add(Program(
            id=program_id,
            institution_id=institution_id,
            name="CSV API Test Program",
            code=f"CAPI-{uuid4().hex[:8]}",
        ))
        session.flush()

        session.add(Cohort(
            id=cohort_id,
            institution_id=institution_id,
            program_id=program_id,
            name="CSV API Test Cohort",
            academic_year="2026-2027",
            code=f"CAPC-{uuid4().hex[:8]}",
        ))

        session.add(UserIdentity(
            id=user_id,
            issuer=issuer,
            subject=subject,
            status="active",
        ))
        session.flush()

        session.add(Connector(
            institution_id=institution_id,
            program_id=program_id,
            connector_key=connector_key,
            name="CSV API Test Connector",
            status="active",
        ))

        session.add(AccessGrant(
            id=grant_id,
            institution_id=institution_id,
            user_id=user_id,
            program_id=program_id,
            cohort_id=cohort_id,
            role="access_administrator",
            status="active",
            revision=1,
        ))

        session.add_all([
            AccessGrant(
                institution_id=institution_id,
                user_id=user_id,
                program_id=program_id,
                cohort_id=cohort_id,
                role="counselor",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=user_id,
                program_id=program_id,
                cohort_id=cohort_id,
                role="program_owner",
                status="active",
                revision=1,
            ),
        ])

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

    try:
        with TestClient(app) as client:
            yield client, {
                "institution_id": institution_id,
                "program_id": program_id,
                "cohort_id": cohort_id,
                "user_id": user_id,
                "grant_id": grant_id,
                "connector_key": connector_key,
                "factory": factory,
            }
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

        with factory.begin() as session:
            session.execute(delete(P3TriggerOutbox).where(
                P3TriggerOutbox.institution_id == institution_id
            ))
            session.execute(delete(CaseEvent).where(
                CaseEvent.institution_id == institution_id
            ))
            session.execute(delete(FollowUp).where(
                FollowUp.institution_id == institution_id
            ))
            session.execute(delete(SupportCase).where(
                SupportCase.institution_id == institution_id
            ))
            session.execute(delete(AccessGrant).where(
                AccessGrant.institution_id == institution_id
            ))
            session.execute(delete(LearnerSourceAlias).where(
                LearnerSourceAlias.institution_id == institution_id
            ))
            session.execute(delete(Enrollment).where(
                Enrollment.institution_id == institution_id
            ))
            session.execute(delete(Learner).where(
                Learner.institution_id == institution_id
            ))
            session.execute(delete(Connector).where(
                Connector.institution_id == institution_id
            ))
            session.execute(delete(Cohort).where(
                Cohort.institution_id == institution_id
            ))
            session.execute(delete(Program).where(
                Program.institution_id == institution_id
            ))
            session.execute(delete(Institution).where(
                Institution.id == institution_id
            ))
            session.execute(delete(UserIdentity).where(
                UserIdentity.id == user_id
            ))


def _payload(context):
    return {
        "connector_key": context["connector_key"],
        "csv_content": (
            "external_entity_key,learner_status,program_id,cohort_id,"
            "enrollment_status,start_at\n"
            f"EXT-API-001,active,{context['program_id']},"
            f"{context['cohort_id']},active,2026-11-25T10:00:00+00:00\n"
        ),
    }


def test_authorized_admin_can_preview_csv(import_api_context):
    client, context = import_api_context

    response = client.post(
        "/api/v1/imports/learners/preview",
        params={"institution_id": str(context["institution_id"])},
        json=_payload(context),
    )

    assert response.status_code == 200, response.text
    assert response.json()["total_rows"] == 1
    assert response.json()["valid_rows"] == 1
    assert response.json()["preview_only"] is True


def test_counselor_cannot_preview_csv(import_api_context):
    client, context = import_api_context

    with context["factory"].begin() as session:
        # Remove only the fixture's administrator grant. The separate
        # counselor grant remains active, so preview must be denied.
        grant = session.get(AccessGrant, context["grant_id"])
        assert grant is not None
        session.delete(grant)

    response = client.post(
        "/api/v1/imports/learners/preview",
        params={"institution_id": str(context["institution_id"])},
        json=_payload(context),
    )

    assert response.status_code == 403, response.text



def test_import_csv_is_repeat_safe(import_api_context):
    client, context = import_api_context
    url = "/api/v1/imports/learners"
    params = {"institution_id": str(context["institution_id"])}
    payload = _payload(context)

    first = client.post(url, params=params, json=payload)
    assert first.status_code == 200, first.text
    first_data = first.json()
    assert first_data["preview_only"] is False
    assert first_data["valid_rows"] == 1
    assert first_data["created_learners"] == 1
    assert first_data["created_enrollments"] == 1
    assert first_data["unchanged_rows"] == 0

    second = client.post(url, params=params, json=payload)
    assert second.status_code == 200, second.text
    second_data = second.json()
    assert second_data["created_learners"] == 0
    assert second_data["created_enrollments"] == 0
    assert second_data["unchanged_rows"] == 1

    with context["factory"]() as session:
        assert session.query(Learner).filter_by(
            institution_id=context["institution_id"]
        ).count() == 1
        assert session.query(Enrollment).filter_by(
            institution_id=context["institution_id"]
        ).count() == 1
        assert session.query(LearnerSourceAlias).filter_by(
            institution_id=context["institution_id"]
        ).count() == 1


def test_import_rechecks_disabled_identity_before_write(
    import_api_context, monkeypatch
):
    client, context = import_api_context
    original_preview = api_v1.preview_learner_csv

    def preview_then_disable(session, **kwargs):
        result = original_preview(session, **kwargs)
        with context["factory"].begin() as disable_session:
            identity = disable_session.get(
                UserIdentity, context["user_id"]
            )
            identity.status = "disabled"
        return result

    monkeypatch.setattr(
        api_v1, "preview_learner_csv", preview_then_disable
    )

    response = client.post(
        "/api/v1/imports/learners",
        params={"institution_id": str(context["institution_id"])},
        json=_payload(context),
    )

    assert response.status_code == 403, response.text

    with context["factory"]() as session:
        assert session.query(Learner).filter_by(
            institution_id=context["institution_id"]
        ).count() == 0
        assert session.query(Enrollment).filter_by(
            institution_id=context["institution_id"]
        ).count() == 0


def test_integrated_import_case_follow_up_resolution_and_summary(
    import_api_context,
):
    client, context = import_api_context
    institution_id = context["institution_id"]
    program_id = context["program_id"]
    cohort_id = context["cohort_id"]

    imported = client.post(
        "/api/v1/imports/learners",
        params={"institution_id": str(institution_id)},
        json=_payload(context),
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["created_learners"] == 1
    assert imported.json()["created_enrollments"] == 1

    with context["factory"]() as session:
        enrollment = session.query(Enrollment).filter_by(
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
        ).one()
        enrollment_id = enrollment.id

    created = client.post(
        "/api/v1/cases",
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "enrollment_id": str(enrollment_id),
            "concern": "Integrated CSV import follow-up concern",
        },
        headers={"Idempotency-Key": "integrated-import-case-create-001"},
    )
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]
    assert created.json()["status"] == "new"
    assert created.json()["revision"] == 1

    action_url = f"/api/v1/cases/{case_id}/actions"

    assigned = client.post(
        action_url,
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "expected_revision": 1,
            "action": "assign",
            "assignee_id": str(context["user_id"]),
        },
        headers={"Idempotency-Key": "integrated-case-assign-001"},
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["status"] == "assigned"
    assert assigned.json()["revision"] == 2

    started = client.post(
        action_url,
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "expected_revision": 2,
            "action": "start",
        },
        headers={"Idempotency-Key": "integrated-case-start-001"},
    )
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "in_progress"
    assert started.json()["revision"] == 3

    scheduled = client.post(
        action_url,
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "expected_revision": 3,
            "action": "follow_up",
            "follow_up_title": "Contact imported learner",
            "follow_up_owner_id": "integrated-follow-up-owner",
            "follow_up_due_at": "2026-12-01T10:00:00+00:00",
        },
        headers={"Idempotency-Key": "integrated-case-follow-up-001"},
    )
    assert scheduled.status_code == 200, scheduled.text
    assert scheduled.json()["status"] == "open"
    assert scheduled.json()["revision"] == 1
    follow_up_id = scheduled.json()["follow_up_id"]

    completed = client.patch(
        f"/api/v1/follow-ups/{follow_up_id}",
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "expected_revision": 1,
            "status": "completed",
        },
        headers={"Idempotency-Key": "integrated-follow-up-complete-001"},
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"
    assert completed.json()["revision"] == 2
    assert completed.json()["completed_at"] is not None

    resolved = client.post(
        action_url,
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "expected_revision": 4,
            "action": "resolve",
            "disposition": "Learner contacted and follow-up completed",
        },
        headers={"Idempotency-Key": "integrated-case-resolve-001"},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["revision"] == 5

    listed = client.get(
        "/api/v1/cases",
        params={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "cohort_id": str(cohort_id),
        },
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["count"] == 1
    assert listed.json()["items"][0]["id"] == case_id
    assert listed.json()["items"][0]["status"] == "resolved"
    assert listed.json()["scope_rechecked"] is True

    summary = client.get(
        "/api/v1/operations/summary",
        params={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "cohort_id": str(cohort_id),
        },
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["learners"] == 1
    assert summary.json()["active_enrollments"] == 1
    assert summary.json()["open_cases"] == 0
    assert summary.json()["open_follow_ups"] == 0
    assert summary.json()["scope_rechecked"] is True

    # Verify durable records through a new database session.
    with context["factory"]() as audit_session:
        case = audit_session.get(SupportCase, UUID(case_id))
        assert case is not None
        assert case.status == "resolved"
        assert case.revision == 5
        assert case.disposition == "Learner contacted and follow-up completed"

        follow_up = audit_session.get(FollowUp, UUID(follow_up_id))
        assert follow_up is not None
        assert follow_up.status == "completed"
        assert follow_up.revision == 2
        assert follow_up.completed_at is not None

        event_types = [
            row[0]
            for row in audit_session.query(CaseEvent.event_type)
            .filter(CaseEvent.case_id == UUID(case_id))
            .order_by(CaseEvent.revision)
            .all()
        ]
        assert event_types == [
            "case_created",
            "assign",
            "start",
            "follow_up_scheduled",
            "resolve",
        ]

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Institution, Program
from backend.app.models.access import UserIdentity, AccessGrant
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user
from backend.app.services.audit_service import record_workflow


@pytest.fixture
def workflow_api_context():
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    user_id = uuid4()
    issuer = "https://workflow-api-test.example"
    subject = f"workflow-api-{user_id}"

    with factory.begin() as session:
        session.add(Institution(
            id=institution_id,
            name="Workflow API Test Institution",
            code=f"WAT-{uuid4().hex[:8]}",
        ))
        session.flush()

        session.add(Program(
            id=program_id,
            institution_id=institution_id,
            name="Workflow API Test Program",
            code=f"WAP-{uuid4().hex[:8]}",
        ))
        session.add(UserIdentity(
            id=user_id,
            issuer=issuer,
            subject=subject,
            status="active",
        ))
        session.flush()

        session.add(AccessGrant(
            institution_id=institution_id,
            user_id=user_id,
            program_id=program_id,
            role="counselor",
            status="active",
            revision=1,
        ))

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

    original = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: principal

    try:
        with TestClient(app) as client:
            yield client, {
                "institution_id": institution_id,
                "program_id": program_id,
                "user_id": user_id,
                "principal": principal,
                "factory": factory,
            }
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)

        from backend.app.models.workflow_audit import WorkflowAuditRecord

        with factory.begin() as session:
            session.query(WorkflowAuditRecord).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(AccessGrant).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(Program).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(Institution).filter_by(
                id=institution_id
            ).delete()
            session.query(UserIdentity).filter_by(
                id=user_id
            ).delete()


def test_workflow_requires_authentication(workflow_api_context):
    client, context = workflow_api_context
    app.dependency_overrides.pop(get_current_user, None)

    response = client.post(
        "/api/workflows/run",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "student_case": {"case_id": "TEST-UNAUTH"},
        },
    )
    assert response.status_code == 401


def test_workflow_allows_authorized_counselor(
    workflow_api_context, monkeypatch
):
    import backend.main as main_module

    client, context = workflow_api_context

    monkeypatch.setattr(
        main_module,
        "run_student_support_workflow",
        lambda *args, **kwargs: SimpleNamespace(
            model_dump=lambda **kw: {"workflow_id": "TEST-WORKFLOW"}
        ),
    )

    response = client.post(
        "/api/workflows/run",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "student_case": {"case_id": "TEST-001"},
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["workflow_id"] == "TEST-WORKFLOW"


def test_workflow_rejects_wrong_program(workflow_api_context):
    client, context = workflow_api_context

    response = client.post(
        "/api/workflows/run",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(uuid4()),
            "student_case": {"case_id": "TEST-OUTSIDE"},
        },
    )

    assert response.status_code == 404


def test_audit_requires_auditor_role(workflow_api_context):
    client, context = workflow_api_context

    reference = record_workflow(
        workflow_id="TEST-AUDIT-001",
        student_case={"case_id": "TEST-001"},
        agent_sequence=[],
        agent_outputs=[],
        triggered_rules=[],
        final_recommendation={},
        errors=[],
        institution_id=str(context["institution_id"]),
        program_id=str(context["program_id"]),
    )

    response = client.get(
        f"/api/audit/{reference}",
        params={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
        },
    )

    assert response.status_code == 404


def test_audit_rejects_cross_program_record(workflow_api_context):
    client, context = workflow_api_context

    reference = record_workflow(
        workflow_id="TEST-AUDIT-002",
        student_case={"case_id": "TEST-002"},
        agent_sequence=[],
        agent_outputs=[],
        triggered_rules=[],
        final_recommendation={},
        errors=[],
        institution_id=str(context["institution_id"]),
        program_id=str(uuid4()),
    )

    with context["factory"].begin() as session:
        session.add(AccessGrant(
            institution_id=context["institution_id"],
            user_id=context["user_id"],
            program_id=context["program_id"],
            role="auditor",
            status="active",
            revision=1,
        ))

    response = client.get(
        f"/api/audit/{reference}",
        params={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
        },
    )

    assert response.status_code == 404

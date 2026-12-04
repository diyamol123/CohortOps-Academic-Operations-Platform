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


def test_workflow_uses_published_policy_and_passes_audit_reference(
    workflow_api_context, monkeypatch
):
    import backend.main as main_module
    from backend.app.services.policy_service import DEFAULT_POLICY

    client, context = workflow_api_context
    configuration_id = str(uuid4())
    policy = {
        **DEFAULT_POLICY,
        "attendance": {
            "high_below": 60,
            "moderate_below": 70,
        },
    }
    captured = {}

    monkeypatch.setattr(
        main_module,
        "resolve_published_support_policy",
        lambda session, *, institution_id, program_id: {
            "policy": policy,
            "configuration_id": configuration_id,
            "revision": 3,
            "content_hash": "a" * 64,
        },
    )

    def fake_workflow(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            model_dump=lambda **kw: {"workflow_id": "TEST-POLICY-WORKFLOW"}
        )

    monkeypatch.setattr(
        main_module, "run_student_support_workflow", fake_workflow
    )

    response = client.post(
        "/api/workflows/run",
        json={
            "institution_id": str(context["institution_id"]),
            "program_id": str(context["program_id"]),
            "student_case": {"case_id": "TEST-POLICY-001"},
        },
    )

    assert response.status_code == 200, response.text
    assert captured["support_policy"] == policy
    assert captured["policy_configuration_id"] == configuration_id
    assert captured["policy_configuration_revision"] == 3
    assert captured["policy_configuration_hash"] == "a" * 64


def test_authenticated_priority_outreach_workflow_and_audit(
    workflow_api_context,
):
    """Run the real workflow as a counselor and retrieve its audit as an auditor."""

    client, context = workflow_api_context

    request = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
        "student_case": {
            "case_id": "TEST-PRIORITY-OUTREACH-API-001",
            "attendance_rate": 68,
            "missed_submissions": 3,
            "engagement_status": "inactive",
            "days_since_last_activity": 18,
            "unresolved_support_tickets": 2,
        },
    }

    # Execute the real five-agent workflow as an authorized counselor.
    response = client.post("/api/workflows/run", json=request)

    assert response.status_code == 200, response.text
    result = response.json()

    recommendation = result["final_recommendation"]
    assert recommendation["action"] == "PRIORITY_OUTREACH"
    assert recommendation["priority_score"] == 100
    assert recommendation["priority_band"] == "HIGH"

    # Verify the deterministic score contribution from each specialist.
    scores = {
        output["agent_name"]: output["score"]
        for output in result["agent_outputs"]
    }
    assert scores["Attendance Agent"] == 30
    assert scores["Engagement Agent"] == 20
    assert scores["Support Load Agent"] == 50

    assert any("75%" in reason for reason in recommendation["reasons"])
    assert any("2 missed submissions" in reason for reason in recommendation["reasons"])

    evidence_sources = {
        item["source"] for item in recommendation["evidence"]
    }
    assert {
        "student_case.attendance_rate",
        "student_case.days_since_last_activity",
        "student_case.missed_submissions",
        "student_case.unresolved_support_tickets",
    }.issubset(evidence_sources)

    assert "RULE-03-LOW-ATTENDANCE-AND-MISSED-WORK" in (
        recommendation["triggered_rules"]
    )
    assert recommendation["reasons"]
    assert recommendation["evidence"]

    # Confirm the actual five-agent execution and conditional route.
    agent_names = [
        output["agent_name"] for output in result["agent_outputs"]
    ]
    assert agent_names == [
        "Case Intake Agent",
        "Attendance Agent",
        "Engagement Agent",
        "Support Load Agent",
        "Student Support Decision Agent",
    ]

    node_trace = result["node_trace"]
    assert any(entry.startswith("Route: ") for entry in node_trace)
    assert "Audit Node" in node_trace

    audit_reference = result["audit_reference"]
    assert audit_reference

    audit_url = f"/api/audit/{audit_reference}"
    audit_params = {
        "institution_id": str(context["institution_id"]),
        "program_id": str(context["program_id"]),
    }

    # Counselor access alone must not authorize audit retrieval.
    denied = client.get(audit_url, params=audit_params)
    assert denied.status_code == 404

    # Add a separate auditor role grant for this test identity.
    with context["factory"].begin() as session:
        session.add(AccessGrant(
            institution_id=context["institution_id"],
            user_id=context["user_id"],
            program_id=context["program_id"],
            role="auditor",
            status="active",
            revision=1,
        ))

    # The now-authorized auditor can retrieve the persisted audit.
    audited = client.get(audit_url, params=audit_params)
    assert audited.status_code == 200, audited.text

    audit = audited.json()
    assert audit["audit_reference"] == audit_reference
    assert audit["workflow_id"] == result["workflow_id"]
    assert audit["input_reference"] == "TEST-PRIORITY-OUTREACH-API-001"
    assert audit["final_recommendation"]["action"] == "PRIORITY_OUTREACH"
    assert audit["final_recommendation"]["priority_score"] == (
        recommendation["priority_score"]
    )
    assert audit["triggered_rules"] == recommendation["triggered_rules"]
    assert audit["agent_sequence"] == agent_names
    assert audit["agent_outputs"] == result["agent_outputs"]
    assert audit["node_trace"] == node_trace
    assert audit["institution_id"] == str(context["institution_id"])
    assert audit["program_id"] == str(context["program_id"])

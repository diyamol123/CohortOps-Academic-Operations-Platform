from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.academic import Institution, Program
from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
    ConfigurationEvent,
)
from backend.app.models.provider_approval import ProviderApprovalEvent
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


@pytest.fixture
def configuration_api_context():
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    admin_id = uuid4()
    operator_id = uuid4()
    issuer = "https://configuration-api-test.example"

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="Configuration API Test Institution",
                code=f"CAT-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add_all([
            UserIdentity(
                id=admin_id,
                issuer=issuer,
                subject=f"admin-{admin_id}",
                status="active",
            ),
            UserIdentity(
                id=operator_id,
                issuer=issuer,
                subject=f"operator-{operator_id}",
                status="active",
            ),
        ])
        session.flush()

        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Configuration API Test Program",
                code=f"CATP-{uuid4().hex[:8]}",
            )
        )
        session.flush()

        session.add_all([
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                cohort_id=None,
                role="configuration_administrator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=operator_id,
                program_id=program_id,
                cohort_id=None,
                role="technical_operator",
                status="active",
                revision=1,
            ),
        ])

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    original = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedPrincipal(
        user_id=admin_id,
        issuer=issuer,
        subject=f"admin-{admin_id}",
    )

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "factory": factory,
                "institution": institution_id,
                "program": program_id,
                "admin": admin_id,
                "operator": operator_id,
                "issuer": issuer,
            }
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)

        with factory.begin() as session:
            session.execute(
                text(
                    "ALTER TABLE provider_approval_events "
                    "DISABLE TRIGGER trg_provider_approval_events_immutable"
                )
            )
            session.query(ProviderApprovalEvent).filter_by(
                institution_id=institution_id
            ).delete()
            session.execute(
                text(
                    "ALTER TABLE provider_approval_events "
                    "ENABLE TRIGGER trg_provider_approval_events_immutable"
                )
            )
            session.query(ConfigurationEvent).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(ConfigurationRevision).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(Configuration).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(AccessGrant).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(Program).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(UserIdentity).filter(
                UserIdentity.id.in_([admin_id, operator_id])
            ).delete()
            session.query(Institution).filter_by(
                id=institution_id
            ).delete()


def _create_configuration(context):
    response = context["client"].post(
        "/api/v1/configurations",
        json={
            "institution_id": str(context["institution"]),
            "program_id": str(context["program"]),
            "kind": "connector",
            "content": {"adapter": "unregistered-test-adapter"},
            "credential_binding": (
                f"secret-ref:{context['institution']}:test-binding"
            ),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_admin_can_read_revisions_and_redacted_audit_events(
    configuration_api_context,
):
    context = configuration_api_context
    configuration_id = _create_configuration(context)

    with context["factory"].begin() as session:
        event = session.query(ConfigurationEvent).filter_by(
            configuration_id=configuration_id
        ).one()
        event.detail = {
            "internal_marker": "must-not-be-returned",
            "credential_value": "must-not-be-returned",
        }

    base = f"/api/v1/configurations/{configuration_id}"

    revisions_response = context["client"].get(f"{base}/revisions")
    assert revisions_response.status_code == 200, revisions_response.text
    revisions = revisions_response.json()
    assert revisions["count"] == 1
    revision = revisions["items"][0]
    assert revision["revision"] == 1
    assert revision["status"] == "draft"
    assert "credential_binding" not in revision

    events_response = context["client"].get(f"{base}/events")
    assert events_response.status_code == 200, events_response.text
    events = events_response.json()
    assert events["count"] == 1
    event = events["items"][0]
    assert event["action"] == "created"
    assert "detail" not in event
    assert "internal_marker" not in str(event)
    assert "must-not-be-returned" not in str(events)


@pytest.mark.parametrize("endpoint", ["revisions", "events"])
def test_non_admin_cannot_read_configuration_history(
    configuration_api_context, endpoint
):
    context = configuration_api_context
    configuration_id = _create_configuration(context)

    operator_principal = AuthenticatedPrincipal(
        user_id=context["operator"],
        issuer=context["issuer"],
        subject=f"operator-{context['operator']}",
    )
    app.dependency_overrides[get_current_user] = lambda: operator_principal

    try:
        response = context["client"].get(
            f"/api/v1/configurations/{configuration_id}/{endpoint}"
        )
        assert response.status_code == 404, response.text
    finally:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedPrincipal(
            user_id=context["admin"],
            issuer=context["issuer"],
            subject=f"admin-{context['admin']}",
        )


def test_model_lifecycle_audit_includes_provider_approval_and_revocation(
    configuration_api_context,
):
    context = configuration_api_context
    client = context["client"]
    institution_id = str(context["institution"])
    program_id = str(context["program"])

    model_content = {
        "provider": "gemini",
        "deployment": "gemini-3.5-flash-lite",
        "enabled": True,
        "allowed_capabilities": ["cohort_investigation"],
        "program_scope": program_id,
        "data_categories": ["cohort_metrics"],
        "timeout_seconds": 15,
        "max_tool_calls": 2,
        "max_context_items": 20,
    }

    created = client.post(
        "/api/v1/configurations",
        json={
            "institution_id": institution_id,
            "program_id": program_id,
            "kind": "model",
            "content": model_content,
            "credential_binding": f"secret-ref:{institution_id}:GEMINI_KEY",
        },
    )
    assert created.status_code == 201, created.text
    config_id = created.json()["id"]

    # Saving a new draft with preserve_credential_binding=True keeps secret binding.
    updated_content = {**model_content, "max_context_items": 25}
    draft = client.patch(
        f"/api/v1/configurations/{config_id}/draft",
        json={
            "expected_revision": 1,
            "content": updated_content,
            "credential_binding": None,
            "preserve_credential_binding": True,
        },
    )
    assert draft.status_code == 200, draft.text
    assert draft.json()["revision"] == 2

    revs = client.get(f"/api/v1/configurations/{config_id}/revisions")
    assert revs.status_code == 200
    assert revs.json()["items"][0]["has_credential_binding"] is True
    assert "credential_binding" not in revs.json()["items"][0]

    assert client.post(
        f"/api/v1/configurations/{config_id}/test",
        json={"expected_revision": 2},
    ).status_code == 200

    assert client.post(
        f"/api/v1/configurations/{config_id}/provider-approval",
        json={"expected_revision": 2},
    ).status_code == 200

    assert client.post(
        f"/api/v1/configurations/{config_id}/publish",
        json={"expected_revision": 2},
    ).status_code == 200

    assert client.post(
        f"/api/v1/configurations/{config_id}/provider-revocation",
        json={"expected_revision": 2, "reason": "V-03.3 disablement verification"},
    ).status_code == 200

    events = client.get(f"/api/v1/configurations/{config_id}/events")
    assert events.status_code == 200
    actions = [item["action"] for item in events.json()["items"]]
    assert "provider_approved" in actions
    assert "provider_revoked" in actions
    assert "published" in actions

"""Authenticated API tests for delegated access-grant preview."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Institution, Program
from backend.app.models.teams import Team
from backend.app.models.access import AccessGrant, AccessGrantEvent, UserIdentity
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


@pytest.fixture
def grant_api_context():
    factory = get_session_factory()
    institution_id = uuid4()
    admin_id = uuid4()
    target_id = uuid4()
    program_id = uuid4()
    issuer = "https://grant-preview-test.example"

    with factory.begin() as session:
        session.add(Institution(
            id=institution_id,
            name="Grant Preview API Test",
            code=f"GPA-{uuid4().hex[:8]}",
        ))
        session.add(Program(
            id=program_id,
            institution_id=institution_id,
            name="Grant Preview Program",
            code=f"GPP-{uuid4().hex[:8]}",
        ))
        session.flush()
        session.add_all([
            Team(
                institution_id=institution_id,
                program_id=program_id,
                id=team_id,
                name=team_id.replace("-", " ").title(),
                status="active",
            )
            for team_id in ("team-a", "team-b")
        ])
        session.flush()
        session.add_all([
            UserIdentity(
                id=admin_id,
                issuer=issuer,
                subject=f"admin-{admin_id}",
                status="active",
            ),
            UserIdentity(
                id=target_id,
                issuer=issuer,
                subject=f"target-{target_id}",
                status="active",
            ),
        ])
        session.flush()
        session.add(AccessGrant(
            institution_id=institution_id,
            user_id=admin_id,
            role="access_administrator",
            status="active",
            revision=1,
            program_id=program_id,
            team_id="team-a",
        ))

    principal = AuthenticatedPrincipal(
        user_id=admin_id,
        issuer=issuer,
        subject=f"admin-{admin_id}",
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
                "factory": factory,
                "institution_id": institution_id,
                "program_id": program_id,
                "admin_id": admin_id,
                "target_id": target_id,
            }
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)

        with factory.begin() as session:
            session.execute(delete(AccessGrantEvent).where(
                AccessGrantEvent.institution_id == institution_id
            ))
            session.execute(delete(AccessGrant).where(
                AccessGrant.institution_id == institution_id
            ))
            session.execute(delete(UserIdentity).where(
                UserIdentity.id.in_([admin_id, target_id])
            ))
            session.execute(delete(Team).where(
                Team.institution_id == institution_id,
                Team.program_id == program_id,
            ))
            session.execute(delete(Program).where(
                Program.id == program_id
            ))
            session.execute(delete(Institution).where(
                Institution.id == institution_id
            ))


def _payload(context, team_id="team-a"):
    return {
        "institution_id": str(context["institution_id"]),
        "user_id": str(context["target_id"]),
        "role": "counselor",
        "program_id": str(context["program_id"]),
        "team_id": team_id,
        "reason": "API preview test",
    }


def test_authenticated_admin_can_preview_grant_without_writing(grant_api_context):
    client, context = grant_api_context

    with context["factory"]() as session:
        before_grants = session.query(AccessGrant).filter_by(
            institution_id=context["institution_id"]
        ).count()
        before_events = session.query(AccessGrantEvent).filter_by(
            institution_id=context["institution_id"]
        ).count()

    response = client.post(
        "/api/v1/access-grants/preview",
        json=_payload(context),
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["target_user_id"] == str(context["target_id"])
    assert result["proposed_grant"]["role"] == "counselor"
    assert result["proposed_grant"]["team_id"] == "team-a"
    assert result["grant_created"] is False
    assert result["audit_event_created"] is False

    with context["factory"]() as session:
        assert session.query(AccessGrant).filter_by(
            institution_id=context["institution_id"]
        ).count() == before_grants
        assert session.query(AccessGrantEvent).filter_by(
            institution_id=context["institution_id"]
        ).count() == before_events


def test_authenticated_admin_cannot_preview_outside_delegated_team(grant_api_context):
    client, context = grant_api_context

    response = client.post(
        "/api/v1/access-grants/preview",
        json=_payload(context, team_id="team-b"),
    )

    assert response.status_code == 404


def test_authenticated_admin_can_create_program_level_operator_grant(
    grant_api_context,
):
    client, context = grant_api_context

    # This administrator is scoped to the program, not to a team.
    with context["factory"].begin() as session:
        admin_grant = session.query(AccessGrant).filter_by(
            institution_id=context["institution_id"],
            user_id=context["admin_id"],
            role="access_administrator",
            status="active",
        ).one()
        admin_grant.team_id = None

    payload = {
        "institution_id": str(context["institution_id"]),
        "user_id": str(context["target_id"]),
        "role": "technical_operator",
        "program_id": str(context["program_id"]),
        "cohort_id": None,
        "team_id": None,
        "reason": "Approved program-level connector operations",
    }
    response = client.post("/api/v1/access-grants", json=payload)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["status"] == "active"

    with context["factory"]() as session:
        grant = session.get(AccessGrant, result["id"])
        assert grant is not None
        assert grant.user_id == context["target_id"]
        assert grant.role == "technical_operator"
        assert grant.program_id == context["program_id"]
        assert grant.cohort_id is None
        assert grant.team_id is None

        event = session.query(AccessGrantEvent).filter_by(
            grant_id=grant.id,
            action="granted",
        ).one()
        assert event.actor_id == context["admin_id"]
        assert event.new_role == "technical_operator"

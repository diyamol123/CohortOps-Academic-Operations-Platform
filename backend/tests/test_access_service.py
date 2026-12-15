"""PostgreSQL integration tests for institution-scoped access control."""

from uuid import uuid4

import pytest

from sqlalchemy import delete, select

from backend.app.models.access import (
    AccessGrant,
    AccessGrantEvent,
    UserIdentity,
)
from backend.app.models.academic import Institution, Program
from backend.app.models.teams import Team
from backend.app.db.session import get_session_factory
from backend.app.services.access_service import (
    AccessDenied,
    AccessValidationError,
    AccessGrantNotFound,
    AccessRevisionConflict,
    create_access_grant,
    preview_access_grant,
    revoke_access_grant,
)


@pytest.fixture
def access_context():
    factory = get_session_factory()

    institution_id = uuid4()
    program_id = uuid4()
    admin_id = uuid4()
    target_id = uuid4()
    outsider_id = uuid4()

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="Access Test Institution",
                code=f"ACCESS-{uuid4().hex[:10]}",
            )
        )
        session.flush()

        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Access Test Program",
                code=f"APRG-{uuid4().hex[:8]}",
            )
        )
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
                issuer="https://test-issuer.example",
                subject=f"admin-{admin_id}",
            ),
            UserIdentity(
                id=target_id,
                issuer="https://test-issuer.example",
                subject=f"target-{target_id}",
            ),
            UserIdentity(
                id=outsider_id,
                issuer="https://test-issuer.example",
                subject=f"outsider-{outsider_id}",
            ),
        ])
        session.flush()

        session.add(
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                team_id="team-a",
                role="access_administrator",
                status="active",
                revision=1,
            )
        )

    context = {
        "factory": factory,
        "institution": institution_id,
        "program": program_id,
        "admin": admin_id,
        "target": target_id,
        "outsider": outsider_id,
    }

    yield context

    with factory.begin() as session:
        session.execute(
            delete(AccessGrantEvent).where(
                AccessGrantEvent.institution_id == institution_id
            )
        )
        session.execute(
            delete(AccessGrant).where(
                AccessGrant.institution_id == institution_id
            )
        )
        session.execute(
            delete(UserIdentity).where(
                UserIdentity.id.in_([admin_id, target_id, outsider_id])
            )
        )
        session.execute(
            delete(Team).where(Team.institution_id == institution_id)
        )
        session.execute(
            delete(Program).where(Program.institution_id == institution_id)
        )
        session.execute(
            delete(Institution).where(Institution.id == institution_id)
        )


def create_counselor_grant(context):
    with context["factory"]() as session:
        return create_access_grant(
            session,
            actor_id=context["admin"],
            institution_id=context["institution"],
            user_id=context["target"],
            role="counselor",
            program_id=context["program"],
            team_id="team-a",
            reason="Approved test access",
        )


def test_administrator_can_grant_access_within_scope(access_context):
    grant_id = create_counselor_grant(access_context)

    with access_context["factory"]() as session:
        grant = session.get(AccessGrant, grant_id)
        events = session.execute(
            select(AccessGrantEvent).where(
                AccessGrantEvent.grant_id == grant_id
            )
        ).scalars().all()

        assert grant.role == "counselor"
        assert grant.status == "active"
        assert grant.revision == 1
        assert len(events) == 1
        assert events[0].action == "granted"
        assert events[0].actor_id == access_context["admin"]


def test_non_administrator_cannot_grant_access(access_context):
    with access_context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=access_context["outsider"],
                institution_id=access_context["institution"],
                user_id=access_context["target"],
                role="counselor",
                program_id=access_context["program"],
                team_id="team-a",
            )


def test_administrator_cannot_grant_outside_team_scope(access_context):
    with access_context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=access_context["admin"],
                institution_id=access_context["institution"],
                user_id=access_context["target"],
                role="counselor",
                program_id=access_context["program"],
                team_id="team-b",
            )


def test_administrator_cannot_delegate_privileged_role(access_context):
    with access_context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=access_context["admin"],
                institution_id=access_context["institution"],
                user_id=access_context["target"],
                role="access_administrator",
                program_id=access_context["program"],
                team_id="team-a",
            )


def test_administrator_cannot_grant_access_to_self(access_context):
    with access_context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=access_context["admin"],
                institution_id=access_context["institution"],
                user_id=access_context["admin"],
                role="counselor",
                program_id=access_context["program"],
                team_id="team-a",
            )


def test_administrator_cannot_delegate_academic_operations_manager(
    access_context,
):
    with access_context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=access_context["admin"],
                institution_id=access_context["institution"],
                user_id=access_context["target"],
                role="academic_operations_manager",
                program_id=access_context["program"],
                team_id="team-a",
            )


def test_revocation_creates_audit_revision(access_context):
    grant_id = create_counselor_grant(access_context)

    with access_context["factory"]() as session:
        revoke_access_grant(
            session,
            actor_id=access_context["admin"],
            institution_id=access_context["institution"],
            grant_id=grant_id,
            expected_revision=1,
            reason="Access no longer required",
        )

    with access_context["factory"]() as session:
        grant = session.get(AccessGrant, grant_id)
        events = session.execute(
            select(AccessGrantEvent)
            .where(AccessGrantEvent.grant_id == grant_id)
            .order_by(AccessGrantEvent.revision)
        ).scalars().all()

        assert grant.status == "revoked"
        assert grant.revision == 2
        assert grant.revoked_at is not None
        assert [event.action for event in events] == [
            "granted", "revoked"
        ]
        assert events[1].revision == 2
        assert events[1].old_role == "counselor"
        assert events[1].new_role is None


def test_stale_revision_is_rejected(access_context):
    grant_id = create_counselor_grant(access_context)

    with access_context["factory"]() as session:
        revoke_access_grant(
            session,
            actor_id=access_context["admin"],
            institution_id=access_context["institution"],
            grant_id=grant_id,
            expected_revision=1,
            reason="First revocation",
        )

    with access_context["factory"]() as session:
        with pytest.raises(AccessRevisionConflict):
            revoke_access_grant(
                session,
                actor_id=access_context["admin"],
                institution_id=access_context["institution"],
                grant_id=grant_id,
                expected_revision=1,
                reason="Stale revocation",
            )


def test_cross_institution_grant_lookup_is_denied(access_context):
    grant_id = create_counselor_grant(access_context)
    other_institution_id = uuid4()

    with access_context["factory"].begin() as session:
        session.add(
            Institution(
                id=other_institution_id,
                name="Other Test Institution",
                code=f"OTHER-{uuid4().hex[:10]}",
            )
        )

    try:
        with access_context["factory"]() as session:
            with pytest.raises(AccessGrantNotFound):
                revoke_access_grant(
                    session,
                    actor_id=access_context["admin"],
                    institution_id=other_institution_id,
                    grant_id=grant_id,
                    expected_revision=1,
                    reason="Cross institution test",
                )
    finally:
        with access_context["factory"].begin() as session:
            session.execute(
                delete(Institution).where(
                    Institution.id == other_institution_id
                )
            )


def test_disabled_identity_cannot_delegate(access_context):
    with access_context["factory"].begin() as session:
        identity = session.get(UserIdentity, access_context["admin"])
        identity.status = "disabled"

    with access_context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=access_context["admin"],
                institution_id=access_context["institution"],
                user_id=access_context["target"],
                role="counselor",
                program_id=access_context["program"],
                team_id="team-a",
            )


def test_effective_access_is_limited_to_granted_program_and_team(
    access_context,
):
    from backend.app.services.scope_service import (
        resolve_effective_access,
        scope_allows,
    )

    create_counselor_grant(access_context)

    with access_context["factory"]() as session:
        access = resolve_effective_access(
            session,
            user_id=access_context["target"],
            institution_id=access_context["institution"],
        )

        assert len(access.grants) == 1
        assert scope_allows(
            access,
            institution_id=access_context["institution"],
            program_id=access_context["program"],
            team_id="team-a",
        )
        assert not scope_allows(
            access,
            institution_id=access_context["institution"],
            program_id=access_context["program"],
            team_id="team-b",
        )
        assert not scope_allows(
            access,
            institution_id=access_context["institution"],
            program_id=uuid4(),
            team_id="team-a",
        )
        assert not scope_allows(
            access,
            institution_id=uuid4(),
            program_id=access_context["program"],
            team_id="team-a",
        )


def test_revoked_grant_disappears_from_effective_access_immediately(
    access_context,
):
    from backend.app.services.scope_service import (
        resolve_effective_access,
        scope_allows,
    )

    grant_id = create_counselor_grant(access_context)

    with access_context["factory"]() as session:
        before = resolve_effective_access(
            session,
            user_id=access_context["target"],
            institution_id=access_context["institution"],
        )
        assert len(before.grants) == 1

    with access_context["factory"]() as session:
        revoke_access_grant(
            session,
            actor_id=access_context["admin"],
            institution_id=access_context["institution"],
            grant_id=grant_id,
            expected_revision=1,
            reason="Immediate revocation test",
        )

    with access_context["factory"]() as session:
        after = resolve_effective_access(
            session,
            user_id=access_context["target"],
            institution_id=access_context["institution"],
        )

        assert after.grants == ()
        assert not scope_allows(
            after,
            institution_id=access_context["institution"],
            program_id=access_context["program"],
            team_id="team-a",
        )


def test_disabled_identity_has_no_effective_access(access_context):
    from backend.app.services.scope_service import resolve_effective_access

    create_counselor_grant(access_context)

    with access_context["factory"].begin() as session:
        identity = session.get(UserIdentity, access_context["target"])
        identity.status = "disabled"

    with access_context["factory"]() as session:
        access = resolve_effective_access(
            session,
            user_id=access_context["target"],
            institution_id=access_context["institution"],
        )

        assert access.grants == ()



def test_preview_access_grant_is_read_only(access_context):
    context = access_context

    # Count before using a separate, fresh session for the preview.
    with context["factory"]() as session:
        before_grants = session.query(AccessGrant).count()
        before_events = session.query(AccessGrantEvent).count()

    with context["factory"]() as session:
        result = preview_access_grant(
            session,
            actor_id=context["admin"],
            institution_id=context["institution"],
            user_id=context["target"],
            role="counselor",
            program_id=context["program"],
            team_id="team-a",
            reason="Preview only",
        )

    assert result["target_user_id"] == str(context["target"])
    assert result["current_active_grants"] == []
    assert result["proposed_grant"]["role"] == "counselor"
    assert result["proposed_grant"]["team_id"] == "team-a"
    assert result["grant_created"] is False
    assert result["audit_event_created"] is False

    # Verify no grant or audit event was written.
    with context["factory"]() as session:
        assert session.query(AccessGrant).count() == before_grants
        assert session.query(AccessGrantEvent).count() == before_events



def test_preview_rejects_scope_outside_administrator_team(access_context):
    context = access_context

    with context["factory"]() as session:
        with pytest.raises(AccessDenied):
            preview_access_grant(
                session,
                actor_id=context["admin"],
                institution_id=context["institution"],
                user_id=context["target"],
                role="counselor",
                program_id=context["program"],
                team_id="team-b",
            )


def test_preview_rejects_privileged_role(access_context):
    context = access_context

    with context["factory"]() as session:
        with pytest.raises(AccessDenied):
            preview_access_grant(
                session,
                actor_id=context["admin"],
                institution_id=context["institution"],
                user_id=context["target"],
                role="access_administrator",
                program_id=context["program"],
                team_id="team-a",
            )


def test_preview_rejects_existing_identical_grant(access_context):
    context = access_context
    create_counselor_grant(context)

    with context["factory"]() as session:
        with pytest.raises(AccessValidationError, match="identical active grant"):
            preview_access_grant(
                session,
                actor_id=context["admin"],
                institution_id=context["institution"],
                user_id=context["target"],
                role="counselor",
                program_id=context["program"],
                team_id="team-a",
            )




def _configure_demo_bootstrap_test(context, monkeypatch):
    import backend.app.services.demo_configuration_bootstrap as bootstrap
    from backend.app.security.oidc import AuthenticatedPrincipal

    monkeypatch.setattr(bootstrap, "ALLOWED_ACTOR_ID", context["admin"])
    monkeypatch.setattr(bootstrap, "ALLOWED_TARGET_ID", context["target"])
    monkeypatch.setattr(bootstrap, "ALLOWED_INSTITUTION_ID", context["institution"])
    monkeypatch.setattr(bootstrap, "ALLOWED_PROGRAM_ID", context["program"])
    monkeypatch.setattr(
        bootstrap, "ALLOWED_TARGET_ISSUER", "https://test-issuer.example"
    )
    monkeypatch.setattr(
        bootstrap, "ALLOWED_TARGET_SUBJECT", f"target-{context['target']}"
    )
    monkeypatch.setattr(bootstrap, "_require_demo_environment", lambda: None)

    principal = AuthenticatedPrincipal(
        user_id=context["admin"],
        issuer="https://test-issuer.example",
        subject=f"admin-{context['admin']}",
    )
    return bootstrap, principal


def _give_programme_wide_test_authority(context):
    with context["factory"].begin() as session:
        grant = session.execute(
            select(AccessGrant).where(
                AccessGrant.user_id == context["admin"],
                AccessGrant.role == "access_administrator",
            )
        ).scalar_one()
        grant.team_id = None


def test_demo_bootstrap_creates_scoped_grant_and_audit_event(
    access_context, monkeypatch
):
    context = access_context
    bootstrap, principal = _configure_demo_bootstrap_test(
        context, monkeypatch
    )
    _give_programme_wide_test_authority(context)

    with context["factory"]() as session:
        grant_id, created = (
            bootstrap.provision_demo_configuration_administrator(
                session,
                principal=principal,
                reason="Approved synthetic P2 demonstration provisioning",
            )
        )

    assert created is True

    with context["factory"]() as session:
        grant = session.get(AccessGrant, grant_id)
        event = session.execute(
            select(AccessGrantEvent).where(
                AccessGrantEvent.grant_id == grant_id
            )
        ).scalar_one()

        assert grant.role == "configuration_administrator"
        assert grant.status == "active"
        assert grant.program_id == context["program"]
        assert grant.cohort_id is None
        assert grant.team_id is None
        assert event.action == "granted"
        assert event.actor_id == context["admin"]
        assert event.new_role == "configuration_administrator"


def test_demo_bootstrap_is_idempotent(access_context, monkeypatch):
    context = access_context
    bootstrap, principal = _configure_demo_bootstrap_test(
        context, monkeypatch
    )
    _give_programme_wide_test_authority(context)

    with context["factory"]() as session:
        first_id, first_created = (
            bootstrap.provision_demo_configuration_administrator(
                session,
                principal=principal,
                reason="Idempotency test",
            )
        )

    with context["factory"]() as session:
        second_id, second_created = (
            bootstrap.provision_demo_configuration_administrator(
                session,
                principal=principal,
                reason="Idempotency test",
            )
        )

    assert first_id == second_id
    assert first_created is True
    assert second_created is False


def test_demo_bootstrap_rejects_team_scoped_administrator(
    access_context, monkeypatch
):
    context = access_context
    bootstrap, principal = _configure_demo_bootstrap_test(
        context, monkeypatch
    )

    with context["factory"]() as session:
        with pytest.raises(AccessDenied):
            bootstrap.provision_demo_configuration_administrator(
                session,
                principal=principal,
                reason="Must reject narrower authority",
            )


def test_demo_bootstrap_rejects_unauthorized_operator(
    access_context, monkeypatch
):
    context = access_context
    bootstrap, principal = _configure_demo_bootstrap_test(
        context, monkeypatch
    )

    from backend.app.security.oidc import AuthenticatedPrincipal

    unauthorized = AuthenticatedPrincipal(
        user_id=context["outsider"],
        issuer="https://test-issuer.example",
        subject=f"outsider-{context['outsider']}",
    )

    with context["factory"]() as session:
        with pytest.raises(AccessDenied):
            bootstrap.provision_demo_configuration_administrator(
                session,
                principal=unauthorized,
                reason="Unauthorized operator must be rejected",
            )


def test_demo_bootstrap_revocation_is_audited(
    access_context, monkeypatch
):
    context = access_context
    bootstrap, principal = _configure_demo_bootstrap_test(
        context, monkeypatch
    )
    _give_programme_wide_test_authority(context)

    with context["factory"]() as session:
        grant_id, created = (
            bootstrap.provision_demo_configuration_administrator(
                session,
                principal=principal,
                reason="Provision for revocation test",
            )
        )

    assert created is True

    with context["factory"]() as session:
        revoked_id, revision = (
            bootstrap.revoke_demo_configuration_administrator(
                session,
                principal=principal,
                expected_revision=1,
                reason="Revocation test",
            )
        )

    assert revoked_id == grant_id
    assert revision == 2

    with context["factory"]() as session:
        grant = session.get(AccessGrant, grant_id)
        events = session.execute(
            select(AccessGrantEvent)
            .where(AccessGrantEvent.grant_id == grant_id)
            .order_by(AccessGrantEvent.revision)
        ).scalars().all()

        assert grant.status == "revoked"
        assert grant.revision == 2
        assert len(events) == 2
        assert events[0].action == "granted"
        assert events[1].action == "revoked"
        assert events[1].actor_id == context["admin"]


def test_demo_bootstrap_environment_guard_rejects_disabled_flag(
    monkeypatch,
):
    import backend.app.services.demo_configuration_bootstrap as bootstrap

    monkeypatch.setenv("P2_DEMO_BOOTSTRAP_ENABLED", "false")

    with pytest.raises(AccessDenied, match="disabled"):
        bootstrap._require_demo_environment()

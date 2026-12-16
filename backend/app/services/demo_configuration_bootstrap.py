
"""Restricted and auditable P2 synthetic-demo access bootstrap."""

import os
import uuid
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.session import get_database_url
from backend.app.models.access import AccessGrant, AccessGrantEvent
from backend.app.models.academic import Program
from backend.app.security.oidc import AuthenticatedPrincipal
from backend.app.services.access_service import (
    AccessDenied,
    AccessValidationError,
    _require_active_identity,
    _require_delegation_authority,
    _require_fresh_session,
    _utc_now,
)


# Fixed allowlist approved by the maintainer.
ALLOWED_ACTOR_ID = uuid.UUID(
    "14f9bbc9-ef9d-5bae-8595-dd70326a6bad"
)
ALLOWED_TARGET_ID = uuid.UUID(
    "dedecf6e-af29-4b1f-8c81-c8347f60fc9a"
)
ALLOWED_INSTITUTION_ID = uuid.UUID(
    "9ff310b8-e9ec-5065-8e91-2728d2150b06"
)
ALLOWED_PROGRAM_ID = uuid.UUID(
    "988f84f9-6ade-5390-ac7a-10c7fc5be92a"
)

ALLOWED_TARGET_ISSUER = "http" + "://" + "localhost:8180" + "/realms/cohortops"
ALLOWED_TARGET_SUBJECT = "bd5d32b6-4297-4bab-b9aa-952b1a38d35e"
EXPECTED_OIDC_ISSUER = "http" + "://" + "localhost:8180" + "/realms/cohortops"
EXPECTED_DATABASE = "cohortops_p1"
EXPECTED_DATABASE_HOST = "db"
EXPECTED_ENVIRONMENT = "docker"


def _require_demo_environment() -> None:
    """Fail closed unless the explicitly approved demo environment is enabled."""

    if os.getenv("P2_DEMO_BOOTSTRAP_ENABLED", "false").lower() != "true":
        raise AccessDenied("P2 demo bootstrap is disabled.")

    if os.getenv("APP_ENV") != EXPECTED_ENVIRONMENT:
        raise AccessDenied("P2 demo bootstrap is unavailable in this environment.")

    if os.getenv("OIDC_ISSUER") != EXPECTED_OIDC_ISSUER:
        raise AccessDenied("Unexpected OIDC issuer.")

    try:
        database_url = get_database_url()
        database_host = database_url.host
        database_name = database_url.database
    except Exception as exc:
        raise AccessDenied("Unable to verify the demo database.") from exc

    if (
        database_host != EXPECTED_DATABASE_HOST
        or database_name != EXPECTED_DATABASE
    ):
        raise AccessDenied("P2 demo bootstrap is restricted to the approved database.")


def _require_approved_operator(session: Session, principal: AuthenticatedPrincipal):
    """Verify the actual authenticated operator and its delegation authority."""

    if not isinstance(principal, AuthenticatedPrincipal):
        raise AccessDenied("A verified authenticated principal is required.")

    if principal.user_id != ALLOWED_ACTOR_ID:
        raise AccessDenied("Operator is not approved for P2 demo provisioning.")

    operator = _require_active_identity(session, principal.user_id)

    if (
        operator.issuer != principal.issuer
        or operator.subject != principal.subject
    ):
        raise AccessDenied("Authenticated operator identity mismatch.")

    _require_delegation_authority(
        session,
        actor_id=principal.user_id,
        institution_id=ALLOWED_INSTITUTION_ID,
        target_program_id=ALLOWED_PROGRAM_ID,
        target_cohort_id=None,
        target_team_id=None,
    )

    return operator


def _require_reason(reason: str) -> str:
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise AccessValidationError("A reason of 1–1000 characters is required.")
    return reason.strip()


def provision_demo_configuration_administrator(
    session: Session,
    *,
    principal: AuthenticatedPrincipal,
    reason: str,
    correlation_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, bool]:
    """Provision only the approved demo identity and exact programme scope."""

    _require_demo_environment()
    _require_fresh_session(session)
    reason = _require_reason(reason)

    if principal.user_id == ALLOWED_TARGET_ID:
        raise AccessDenied("Self-provisioning is prohibited.")

    correlation_id = correlation_id or uuid.uuid4()

    with session.begin():
        _require_approved_operator(session, principal)

        target = _require_active_identity(session, ALLOWED_TARGET_ID)

        if (
            target.issuer != ALLOWED_TARGET_ISSUER
            or target.subject != ALLOWED_TARGET_SUBJECT
        ):
            raise AccessDenied("Target identity does not match the approved demo identity.")

        program = session.execute(
            select(Program).where(
                Program.id == ALLOWED_PROGRAM_ID,
                Program.institution_id == ALLOWED_INSTITUTION_ID,
            )
        ).scalar_one_or_none()

        if program is None:
            raise AccessDenied("Approved programme does not belong to the approved institution.")

        existing = session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.institution_id == ALLOWED_INSTITUTION_ID,
                AccessGrant.user_id == ALLOWED_TARGET_ID,
                AccessGrant.role == "configuration_administrator",
                AccessGrant.status == "active",
            )
            .with_for_update()
        ).scalars().all()

        for grant in existing:
            if (
                grant.program_id == ALLOWED_PROGRAM_ID
                and grant.cohort_id is None
                and grant.team_id is None
            ):
                return grant.id, False

        if existing:
            raise AccessDenied(
                "An active configuration-administrator grant exists in another scope."
            )

        grant = AccessGrant(
            institution_id=ALLOWED_INSTITUTION_ID,
            user_id=ALLOWED_TARGET_ID,
            program_id=ALLOWED_PROGRAM_ID,
            cohort_id=None,
            team_id=None,
            role="configuration_administrator",
            status="active",
            revision=1,
            granted_by=principal.user_id,
        )

        session.add(grant)
        session.flush()

        session.add(
            AccessGrantEvent(
                institution_id=ALLOWED_INSTITUTION_ID,
                grant_id=grant.id,
                revision=1,
                actor_id=principal.user_id,
                action="granted",
                old_role=None,
                new_role="configuration_administrator",
                old_program_id=None,
                new_program_id=ALLOWED_PROGRAM_ID,
                old_cohort_id=None,
                new_cohort_id=None,
                old_team_id=None,
                new_team_id=None,
                correlation_id=correlation_id,
                decision_at=_utc_now(),
                reason=reason,
            )
        )

        session.flush()
        return grant.id, True


def revoke_demo_configuration_administrator(
    session: Session,
    *,
    principal: AuthenticatedPrincipal,
    expected_revision: int,
    reason: str,
    correlation_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, int]:
    """Revoke only the approved demo grant with a revision-checked audit event."""

    _require_demo_environment()
    _require_fresh_session(session)
    reason = _require_reason(reason)

    if expected_revision < 1:
        raise AccessValidationError("A positive expected revision is required.")

    correlation_id = correlation_id or uuid.uuid4()

    with session.begin():
        _require_approved_operator(session, principal)

        target = _require_active_identity(session, ALLOWED_TARGET_ID)

        if (
            target.issuer != ALLOWED_TARGET_ISSUER
            or target.subject != ALLOWED_TARGET_SUBJECT
        ):
            raise AccessDenied("Target identity does not match the approved demo identity.")

        grant = session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.institution_id == ALLOWED_INSTITUTION_ID,
                AccessGrant.user_id == ALLOWED_TARGET_ID,
                AccessGrant.program_id == ALLOWED_PROGRAM_ID,
                AccessGrant.cohort_id.is_(None),
                AccessGrant.team_id.is_(None),
                AccessGrant.role == "configuration_administrator",
                AccessGrant.status == "active",
            )
            .with_for_update()
        ).scalar_one_or_none()

        if grant is None:
            raise AccessDenied("No active approved demo grant exists.")

        if grant.revision != expected_revision:
            raise AccessValidationError("Grant revision conflict; refresh before revoking.")

        old_revision = grant.revision
        old_role = grant.role
        old_program_id = grant.program_id
        old_cohort_id = grant.cohort_id
        old_team_id = grant.team_id

        grant.status = "revoked"
        grant.revoked_at = _utc_now()
        grant.revision += 1

        session.add(
            AccessGrantEvent(
                institution_id=ALLOWED_INSTITUTION_ID,
                grant_id=grant.id,
                revision=grant.revision,
                actor_id=principal.user_id,
                action="revoked",
                old_role=old_role,
                new_role=None,
                old_program_id=old_program_id,
                new_program_id=None,
                old_cohort_id=old_cohort_id,
                new_cohort_id=None,
                old_team_id=old_team_id,
                new_team_id=None,
                correlation_id=correlation_id,
                decision_at=_utc_now(),
                reason=reason,
            )
        )

        session.flush()
        return grant.id, grant.revision


def provision_demo_connector_refresh_quota(
    session: Session,
    *,
    principal: AuthenticatedPrincipal,
    reason: str,
    correlation_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, bool]:
    """Create only the approved institution's connector-refresh quota."""

    from backend.app.models.c02_controls import WorkloadQuotaPolicy, QuotaPolicyBootstrapEvent

    _require_demo_environment()
    _require_fresh_session(session)
    reason = _require_reason(reason)
    correlation_id = correlation_id or uuid.uuid4()

    with session.begin():
        _require_approved_operator(session, principal)

        program = session.execute(
            select(Program).where(
                Program.id == ALLOWED_PROGRAM_ID,
                Program.institution_id == ALLOWED_INSTITUTION_ID,
            ).with_for_update()
        ).scalar_one_or_none()
        if program is None:
            raise AccessDenied("Approved programme does not belong to the approved institution.")

        policy = session.execute(
            select(WorkloadQuotaPolicy).where(
                WorkloadQuotaPolicy.institution_id == ALLOWED_INSTITUTION_ID,
                WorkloadQuotaPolicy.workload_key == "connector_refresh",
            ).with_for_update()
        ).scalar_one_or_none()

        if policy is not None:
            if policy.enabled:
                return policy.id, False
            raise AccessDenied("An existing connector-refresh quota is disabled; automatic reactivation is prohibited.")

        policy = WorkloadQuotaPolicy(
            institution_id=ALLOWED_INSTITUTION_ID,
            workload_key="connector_refresh",
            max_units=2,
            window_seconds=3600,
            enabled=True,
            revision=1,
        )
        session.add(policy)
        session.flush()

        session.add(QuotaPolicyBootstrapEvent(
            institution_id=ALLOWED_INSTITUTION_ID,
            policy_id=policy.id,
            actor_id=principal.user_id,
            revision=1,
            action="created",
            old_max_units=None,
            new_max_units=2,
            old_window_seconds=None,
            new_window_seconds=3600,
            old_enabled=None,
            new_enabled=True,
            correlation_id=correlation_id,
            reason=reason,
        ))
        session.flush()
        return policy.id, True

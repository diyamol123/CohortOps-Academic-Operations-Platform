"""Institution-scoped access grant and revocation services."""

import uuid

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.access import (
    AccessGrant,
    AccessGrantEvent,
    UserIdentity,
)


class AccessError(Exception):
    """Base access-control error."""


class AccessDenied(AccessError):
    """The actor does not have authority for this operation."""


class AccessValidationError(AccessError):
    """The requested grant is invalid."""


class AccessGrantNotFound(AccessError):
    """The requested grant does not exist in the supplied institution."""


class AccessRevisionConflict(AccessError):
    """The grant has changed since the caller last read it."""


DELEGABLE_ROLES = {
    "counselor",
    "program_owner",
    "auditor",
    "technical_operator",
}


def _require_fresh_session(session: Session) -> None:
    if session.in_transaction():
        raise AccessValidationError(
            "Access operations require a fresh database session."
        )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _require_active_identity(session: Session, user_id: uuid.UUID):
    identity = session.execute(
        select(UserIdentity).where(
            UserIdentity.id == user_id,
            UserIdentity.status == "active",
        )
    ).scalar_one_or_none()

    if identity is None:
        raise AccessDenied("The identity is missing or disabled.")

    return identity


def _require_delegation_authority(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    target_program_id: uuid.UUID | None,
    target_cohort_id: uuid.UUID | None,
    target_team_id: str | None,
):
    _require_active_identity(session, actor_id)

    grants = session.execute(
        select(AccessGrant).where(
            AccessGrant.user_id == actor_id,
            AccessGrant.institution_id == institution_id,
            AccessGrant.role == "access_administrator",
            AccessGrant.status == "active",
        ).with_for_update()
    ).scalars().all()

    for grant in grants:
        program_allowed = (
            grant.program_id is None
            or grant.program_id == target_program_id
        )
        cohort_allowed = (
            grant.cohort_id is None
            or grant.cohort_id == target_cohort_id
        )
        team_allowed = (
            grant.team_id is None
            or grant.team_id == target_team_id
        )

        if program_allowed and cohort_allowed and team_allowed:
            return grant

    raise AccessDenied(
        "No active access-administrator grant covers the requested scope."
    )



def preview_access_grant(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    team_id: str | None = None,
    reason: str | None = None,
) -> dict:
    """Preview a delegated grant without creating a grant or audit event."""

    _require_fresh_session(session)

    if role not in DELEGABLE_ROLES:
        raise AccessDenied(
            "This role cannot be delegated through the standard grant service."
        )

    if actor_id == user_id:
        raise AccessDenied(
            "Administrators cannot grant roles to their own identity."
        )

    if reason is not None and len(reason) > 1000:
        raise AccessValidationError("Reason cannot exceed 1000 characters.")

    with session.begin():
        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=program_id,
            target_cohort_id=cohort_id,
            target_team_id=team_id,
        )
        _require_active_identity(session, user_id)

        current = session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.institution_id == institution_id,
                AccessGrant.user_id == user_id,
                AccessGrant.status == "active",
            )
            .order_by(AccessGrant.granted_at, AccessGrant.id)
        ).scalars().all()

        duplicate = any(
            grant.role == role
            and grant.program_id == program_id
            and grant.cohort_id == cohort_id
            and grant.team_id == team_id
            for grant in current
        )
        if duplicate:
            raise AccessValidationError(
                "An identical active grant already exists."
            )

        def serialize(grant):
            return {
                "id": str(grant.id),
                "role": grant.role,
                "program_id": (
                    str(grant.program_id) if grant.program_id else None
                ),
                "cohort_id": (
                    str(grant.cohort_id) if grant.cohort_id else None
                ),
                "team_id": grant.team_id,
                "status": grant.status,
                "revision": grant.revision,
            }

        proposed = {
            "id": None,
            "role": role,
            "program_id": str(program_id) if program_id else None,
            "cohort_id": str(cohort_id) if cohort_id else None,
            "team_id": team_id,
            "status": "proposed",
            "revision": None,
        }

        current_items = [serialize(grant) for grant in current]

        return {
            "institution_id": str(institution_id),
            "target_user_id": str(user_id),
            "current_active_grants": current_items,
            "proposed_grant": proposed,
            "grant_set_after_proposal": current_items + [proposed],
            "grant_created": False,
            "audit_event_created": False,
        }


def create_access_grant(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    team_id: str | None = None,
    reason: str | None = None,
    correlation_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Create a grant only within the actor's current delegated scope."""

    _require_fresh_session(session)
    correlation_id = correlation_id or uuid.uuid4()

    if role not in DELEGABLE_ROLES:
        raise AccessDenied(
            "This role cannot be delegated through the standard grant service."
        )

    if actor_id == user_id:
        raise AccessDenied(
            "Administrators cannot grant roles to their own identity."
        )

    if reason is not None and len(reason) > 1000:
        raise AccessValidationError("Reason cannot exceed 1000 characters.")

    with session.begin():
        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=program_id,
            target_cohort_id=cohort_id,
            target_team_id=team_id,
        )

        _require_active_identity(session, user_id)

        grant = AccessGrant(
            institution_id=institution_id,
            user_id=user_id,
            program_id=program_id,
            cohort_id=cohort_id,
            team_id=team_id,
            role=role,
            status="active",
            revision=1,
            granted_by=actor_id,
        )
        session.add(grant)
        session.flush()

        session.add(
            AccessGrantEvent(
                institution_id=institution_id,
                grant_id=grant.id,
                revision=1,
                actor_id=actor_id,
                action="granted",
                old_role=None,
                new_role=role,
                old_program_id=None,
                new_program_id=program_id,
                old_cohort_id=None,
                new_cohort_id=cohort_id,
                old_team_id=None,
                new_team_id=team_id,
                correlation_id=correlation_id,
                decision_at=_utc_now(),
                reason=reason,
            )
        )
        session.flush()

        return grant.id


def revoke_access_grant(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    grant_id: uuid.UUID,
    expected_revision: int,
    reason: str,
    correlation_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Revoke a grant with scope checks and an atomic audit event."""

    _require_fresh_session(session)
    correlation_id = correlation_id or uuid.uuid4()

    if expected_revision < 1:
        raise AccessValidationError("Expected revision must be positive.")

    if not reason or not reason.strip():
        raise AccessValidationError("A revocation reason is required.")

    with session.begin():
        grant = session.execute(
            select(AccessGrant).where(
                AccessGrant.id == grant_id,
                AccessGrant.institution_id == institution_id,
            ).with_for_update()
        ).scalar_one_or_none()

        if grant is None:
            raise AccessGrantNotFound("Access grant not found.")

        if grant.revision != expected_revision:
            raise AccessRevisionConflict(
                f"Expected revision {expected_revision}; "
                f"current revision is {grant.revision}."
            )

        if grant.status != "active":
            raise AccessValidationError("The grant is already revoked.")

        if grant.role not in DELEGABLE_ROLES:
            raise AccessDenied(
                "This privileged role cannot be revoked through standard delegation."
            )

        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=grant.program_id,
            target_cohort_id=grant.cohort_id,
            target_team_id=grant.team_id,
        )

        old_role = grant.role
        grant.status = "revoked"
        grant.revoked_at = _utc_now()
        grant.revision += 1
        grant.updated_at = _utc_now()

        session.add(
            AccessGrantEvent(
                institution_id=institution_id,
                grant_id=grant.id,
                revision=grant.revision,
                actor_id=actor_id,
                action="revoked",
                old_role=old_role,
                new_role=None,
                old_program_id=grant.program_id,
                new_program_id=grant.program_id,
                old_cohort_id=grant.cohort_id,
                new_cohort_id=grant.cohort_id,
                old_team_id=grant.team_id,
                new_team_id=grant.team_id,
                correlation_id=correlation_id,
                decision_at=_utc_now(),
                reason=reason.strip(),
            )
        )
        session.flush()

        return grant.id

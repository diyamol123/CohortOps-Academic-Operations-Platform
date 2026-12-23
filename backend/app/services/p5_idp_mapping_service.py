"""AD-01: Institution- and issuer-scoped IdP group mapping lifecycle service."""

import uuid
from contextlib import nullcontext
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort, Program
from backend.app.models.p5_outcomes import IdpGroupMapping, IdpGroupMappingEvent
from backend.app.models.teams import Team
from backend.app.services.access_service import (
    DELEGABLE_ROLES,
    AccessDenied,
    AccessGrantNotFound,
    AccessRevisionConflict,
    AccessValidationError,
    _require_delegation_authority,
)


class IdpMappingNotFound(AccessGrantNotFound):
    """Requested IdP group mapping was not found in institution scope."""


class IdpMappingRevisionConflict(AccessRevisionConflict):
    """IdP group mapping state or revision does not match caller expectation."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _transaction(session: Session):
    return nullcontext() if session.in_transaction() else session.begin()


def _serialize_mapping(mapping: IdpGroupMapping) -> dict:
    return {
        "id": str(mapping.id),
        "institution_id": str(mapping.institution_id),
        "issuer": mapping.issuer,
        "group_name": mapping.group_name,
        "program_id": str(mapping.program_id) if mapping.program_id else None,
        "cohort_id": str(mapping.cohort_id) if mapping.cohort_id else None,
        "team_id": mapping.team_id,
        "role": mapping.role,
        "status": mapping.status,
        "revision": mapping.revision,
        "previewed_at": (
            mapping.previewed_at.isoformat() if mapping.previewed_at else None
        ),
        "published_at": (
            mapping.published_at.isoformat() if mapping.published_at else None
        ),
        "revoked_at": (
            mapping.revoked_at.isoformat() if mapping.revoked_at else None
        ),
        "created_at": mapping.created_at.isoformat(),
        "updated_at": mapping.updated_at.isoformat(),
    }


def _serialize_event(event: IdpGroupMappingEvent) -> dict:
    return {
        "id": str(event.id),
        "mapping_id": str(event.mapping_id),
        "revision": event.revision,
        "action": event.action,
        "actor_id": str(event.actor_id),
        "reason": event.reason,
        "correlation_id": str(event.correlation_id),
        "occurred_at": event.occurred_at.isoformat(),
        "snapshot": event.snapshot,
    }


def _validate_target_scope(
    session: Session,
    *,
    institution_id: uuid.UUID,
    issuer: str,
    group_name: str,
    role: str,
    program_id: uuid.UUID | None,
    cohort_id: uuid.UUID | None,
    team_id: str | None,
    actor_groups: tuple[str, ...] = (),
) -> tuple[str, str]:
    clean_issuer = issuer.strip()
    clean_group = group_name.strip()
    if not clean_issuer:
        raise AccessValidationError("Issuer must not be empty.")
    if not clean_group:
        raise AccessValidationError("Group name must not be empty.")
    if role not in DELEGABLE_ROLES:
        raise AccessDenied(
            "IdP group mappings may only delegate standard non-administrative roles."
        )
    if clean_group in actor_groups:
        raise AccessDenied(
            "Administrators cannot manage an IdP group mapping that applies to their own group membership."
        )
    if cohort_id is not None and program_id is None:
        raise AccessValidationError("Cohort-scoped mapping requires a program_id.")
    if team_id is not None and program_id is None:
        raise AccessValidationError("Team-scoped mapping requires a program_id.")

    if program_id is not None:
        prog = session.execute(
            select(Program).where(
                Program.institution_id == institution_id,
                Program.id == program_id,
                Program.status == "active",
            )
        ).scalar_one_or_none()
        if prog is None:
            raise AccessValidationError("Target program is missing or inactive.")

    if cohort_id is not None:
        cohort = session.execute(
            select(Cohort).where(
                Cohort.institution_id == institution_id,
                Cohort.program_id == program_id,
                Cohort.id == cohort_id,
                Cohort.status == "active",
            )
        ).scalar_one_or_none()
        if cohort is None:
            raise AccessValidationError("Target cohort is missing or inactive.")

    if team_id is not None:
        team = session.execute(
            select(Team).where(
                Team.institution_id == institution_id,
                Team.program_id == program_id,
                Team.id == team_id,
                Team.status == "active",
            )
        ).scalar_one_or_none()
        if team is None:
            raise AccessValidationError("Target team is missing or inactive.")

    return clean_issuer, clean_group


def _record_event(
    session: Session,
    *,
    mapping: IdpGroupMapping,
    action: str,
    actor_id: uuid.UUID,
    reason: str | None,
) -> IdpGroupMappingEvent:
    event = IdpGroupMappingEvent(
        institution_id=mapping.institution_id,
        mapping_id=mapping.id,
        revision=mapping.revision,
        action=action,
        actor_id=actor_id,
        snapshot=_serialize_mapping(mapping),
        reason=reason,
    )
    session.add(event)
    return event


def create_idp_group_mapping_draft(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    issuer: str,
    group_name: str,
    role: str,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    team_id: str | None = None,
    reason: str | None = None,
    actor_groups: tuple[str, ...] = (),
) -> dict:
    """Create a draft IdP group mapping requiring preview before publication."""
    if reason is not None and len(reason) > 1000:
        raise AccessValidationError("Reason cannot exceed 1000 characters.")

    with _transaction(session):
        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=program_id,
            target_cohort_id=cohort_id,
            target_team_id=team_id,
        )
        clean_issuer, clean_group = _validate_target_scope(
            session,
            institution_id=institution_id,
            issuer=issuer,
            group_name=group_name,
            role=role,
            program_id=program_id,
            cohort_id=cohort_id,
            team_id=team_id,
            actor_groups=actor_groups,
        )

        mapping = IdpGroupMapping(
            institution_id=institution_id,
            issuer=clean_issuer,
            group_name=clean_group,
            program_id=program_id,
            cohort_id=cohort_id,
            team_id=team_id,
            role=role,
            status="draft",
            revision=1,
            created_by=actor_id,
        )
        session.add(mapping)
        session.flush()
        _record_event(
            session,
            mapping=mapping,
            action="draft_created",
            actor_id=actor_id,
            reason=reason,
        )
        session.flush()
        return _serialize_mapping(mapping)


def preview_idp_group_mapping(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    issuer: str,
    group_name: str,
    role: str,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    team_id: str | None = None,
    mapping_id: uuid.UUID | None = None,
    expected_revision: int | None = None,
    reason: str | None = None,
    actor_groups: tuple[str, ...] = (),
) -> dict:
    """Preview effect and conflicts of an IdP group mapping before publish."""
    with _transaction(session):
        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=program_id,
            target_cohort_id=cohort_id,
            target_team_id=team_id,
        )
        clean_issuer, clean_group = _validate_target_scope(
            session,
            institution_id=institution_id,
            issuer=issuer,
            group_name=group_name,
            role=role,
            program_id=program_id,
            cohort_id=cohort_id,
            team_id=team_id,
            actor_groups=actor_groups,
        )

        existing_published = session.execute(
            select(IdpGroupMapping).where(
                IdpGroupMapping.institution_id == institution_id,
                IdpGroupMapping.issuer == clean_issuer,
                IdpGroupMapping.group_name == clean_group,
                IdpGroupMapping.status == "published",
            )
        ).scalars().all()

        duplicate = any(
            item.role == role
            and item.program_id == program_id
            and item.cohort_id == cohort_id
            and item.team_id == team_id
            for item in existing_published
        )

        updated_mapping = None
        if mapping_id is not None:
            mapping = session.execute(
                select(IdpGroupMapping)
                .where(
                    IdpGroupMapping.institution_id == institution_id,
                    IdpGroupMapping.id == mapping_id,
                )
                .with_for_update()
            ).scalar_one_or_none()
            if mapping is None:
                raise IdpMappingNotFound("IdP group mapping was not found.")
            if expected_revision is not None and mapping.revision != expected_revision:
                raise IdpMappingRevisionConflict(
                    "IdP group mapping revision has changed."
                )
            if mapping.status != "draft":
                raise IdpMappingRevisionConflict(
                    "Only draft IdP group mappings can be previewed."
                )
            if mapping.group_name in actor_groups:
                raise AccessDenied(
                    "Administrators cannot preview an IdP group mapping for their own group membership."
                )
            now = _utc_now()
            mapping.previewed_at = now
            mapping.previewed_by = actor_id
            mapping.revision += 1
            mapping.updated_at = now
            session.flush()
            _record_event(
                session,
                mapping=mapping,
                action="previewed",
                actor_id=actor_id,
                reason=reason,
            )
            session.flush()
            updated_mapping = _serialize_mapping(mapping)

        return {
            "mapping": updated_mapping,
            "proposed_scope": {
                "institution_id": str(institution_id),
                "issuer": clean_issuer,
                "group_name": clean_group,
                "role": role,
                "program_id": str(program_id) if program_id else None,
                "cohort_id": str(cohort_id) if cohort_id else None,
                "team_id": team_id,
            },
            "existing_published": [_serialize_mapping(item) for item in existing_published],
            "would_duplicate_published": duplicate,
            "non_escalation_checked": True,
        }


def publish_idp_group_mapping(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    mapping_id: uuid.UUID,
    expected_revision: int,
    reason: str | None = None,
    actor_groups: tuple[str, ...] = (),
) -> dict:
    """Publish a previously previewed draft IdP group mapping."""
    if expected_revision < 1:
        raise AccessValidationError("expected_revision must be positive.")

    with _transaction(session):
        mapping = session.execute(
            select(IdpGroupMapping)
            .where(
                IdpGroupMapping.institution_id == institution_id,
                IdpGroupMapping.id == mapping_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if mapping is None:
            raise IdpMappingNotFound("IdP group mapping was not found.")
        if mapping.revision != expected_revision:
            raise IdpMappingRevisionConflict(
                "IdP group mapping revision does not match."
            )
        if mapping.status != "draft":
            raise IdpMappingRevisionConflict(
                "Only draft IdP group mappings can be published."
            )
        if mapping.previewed_at is None:
            raise IdpMappingRevisionConflict(
                "IdP group mapping must be previewed before publication."
            )

        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=mapping.program_id,
            target_cohort_id=mapping.cohort_id,
            target_team_id=mapping.team_id,
        )
        _validate_target_scope(
            session,
            institution_id=institution_id,
            issuer=mapping.issuer,
            group_name=mapping.group_name,
            role=mapping.role,
            program_id=mapping.program_id,
            cohort_id=mapping.cohort_id,
            team_id=mapping.team_id,
            actor_groups=actor_groups,
        )

        duplicate = session.execute(
            select(IdpGroupMapping).where(
                IdpGroupMapping.institution_id == institution_id,
                IdpGroupMapping.issuer == mapping.issuer,
                IdpGroupMapping.group_name == mapping.group_name,
                IdpGroupMapping.role == mapping.role,
                IdpGroupMapping.program_id == mapping.program_id,
                IdpGroupMapping.cohort_id == mapping.cohort_id,
                IdpGroupMapping.team_id == mapping.team_id,
                IdpGroupMapping.status == "published",
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise AccessValidationError(
                "An identical published IdP group mapping already exists."
            )

        now = _utc_now()
        mapping.status = "published"
        mapping.published_at = now
        mapping.published_by = actor_id
        mapping.revision += 1
        mapping.updated_at = now
        session.flush()
        _record_event(
            session,
            mapping=mapping,
            action="published",
            actor_id=actor_id,
            reason=reason,
        )
        session.flush()
        return _serialize_mapping(mapping)


def revoke_idp_group_mapping(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    mapping_id: uuid.UUID,
    expected_revision: int,
    reason: str | None = None,
) -> dict:
    """Revoke an IdP group mapping immediately ending mapped access."""
    if expected_revision < 1:
        raise AccessValidationError("expected_revision must be positive.")

    with _transaction(session):
        mapping = session.execute(
            select(IdpGroupMapping)
            .where(
                IdpGroupMapping.institution_id == institution_id,
                IdpGroupMapping.id == mapping_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if mapping is None:
            raise IdpMappingNotFound("IdP group mapping was not found.")
        if mapping.revision != expected_revision:
            raise IdpMappingRevisionConflict(
                "IdP group mapping revision does not match."
            )
        if mapping.status == "revoked":
            raise IdpMappingRevisionConflict(
                "IdP group mapping is already revoked."
            )

        _require_delegation_authority(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            target_program_id=mapping.program_id,
            target_cohort_id=mapping.cohort_id,
            target_team_id=mapping.team_id,
        )

        now = _utc_now()
        mapping.status = "revoked"
        mapping.revoked_at = now
        mapping.revoked_by = actor_id
        mapping.revision += 1
        mapping.updated_at = now
        session.flush()
        _record_event(
            session,
            mapping=mapping,
            action="revoked",
            actor_id=actor_id,
            reason=reason,
        )
        session.flush()
        return _serialize_mapping(mapping)


def list_idp_group_mappings(
    session: Session,
    *,
    institution_id: uuid.UUID,
    issuer: str | None = None,
    group_name: str | None = None,
    status: str | None = None,
) -> dict:
    """Return IdP group mappings and recent audit events for the institution."""
    stmt = (
        select(IdpGroupMapping)
        .where(IdpGroupMapping.institution_id == institution_id)
        .order_by(IdpGroupMapping.created_at.desc(), IdpGroupMapping.id)
    )
    if issuer:
        stmt = stmt.where(IdpGroupMapping.issuer == issuer.strip())
    if group_name:
        stmt = stmt.where(IdpGroupMapping.group_name == group_name.strip())
    if status:
        stmt = stmt.where(IdpGroupMapping.status == status)

    mappings = session.execute(stmt).scalars().all()
    events = session.execute(
        select(IdpGroupMappingEvent)
        .where(IdpGroupMappingEvent.institution_id == institution_id)
        .order_by(IdpGroupMappingEvent.occurred_at.desc())
        .limit(100)
    ).scalars().all()

    return {
        "mappings": [_serialize_mapping(m) for m in mappings],
        "events": [_serialize_event(e) for e in events],
    }

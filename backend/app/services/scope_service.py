"""Current, institution-scoped authorization resolution."""

from dataclasses import dataclass
import uuid

from sqlalchemy import and_, false, or_, select
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.p5_outcomes import IdpGroupMapping
from backend.app.models.teams import Team
from backend.app.security.oidc import get_bound_idp_groups
from backend.app.services.access_service import AccessDenied


@dataclass(frozen=True)
class ScopeGrant:
    grant_id: uuid.UUID
    institution_id: uuid.UUID
    role: str
    program_id: uuid.UUID | None
    cohort_id: uuid.UUID | None
    team_id: str | None


@dataclass(frozen=True)
class EffectiveAccess:
    user_id: uuid.UUID
    institution_id: uuid.UUID
    grants: tuple[ScopeGrant, ...]


def resolve_effective_access(
    session: Session,
    *,
    user_id: uuid.UUID,
    institution_id: uuid.UUID,
    idp_groups: tuple[str, ...] | None = None,
) -> EffectiveAccess:
    """Resolve active direct grants and published IdP group mappings from the DB."""

    effective_groups = (
        idp_groups if idp_groups is not None else get_bound_idp_groups()
    )

    identity = session.execute(
        select(UserIdentity).where(
            UserIdentity.id == user_id,
            UserIdentity.status == "active",
        )
    ).scalar_one_or_none()

    if identity is None:
        return EffectiveAccess(user_id, institution_id, ())

    rows = session.execute(
        select(AccessGrant).where(
            AccessGrant.user_id == user_id,
            AccessGrant.institution_id == institution_id,
            AccessGrant.status == "active",
        )
    ).scalars().all()

    grants = [
        ScopeGrant(
            grant_id=row.id,
            institution_id=row.institution_id,
            role=row.role,
            program_id=row.program_id,
            cohort_id=row.cohort_id,
            team_id=row.team_id,
        )
        for row in rows
    ]

    if effective_groups:
        mapped_rows = session.execute(
            select(IdpGroupMapping)
            .outerjoin(
                Program,
                and_(
                    Program.institution_id == IdpGroupMapping.institution_id,
                    Program.id == IdpGroupMapping.program_id,
                ),
            )
            .outerjoin(
                Cohort,
                and_(
                    Cohort.institution_id == IdpGroupMapping.institution_id,
                    Cohort.program_id == IdpGroupMapping.program_id,
                    Cohort.id == IdpGroupMapping.cohort_id,
                ),
            )
            .outerjoin(
                Team,
                and_(
                    Team.institution_id == IdpGroupMapping.institution_id,
                    Team.program_id == IdpGroupMapping.program_id,
                    Team.id == IdpGroupMapping.team_id,
                ),
            )
            .where(
                IdpGroupMapping.institution_id == institution_id,
                IdpGroupMapping.issuer == identity.issuer,
                IdpGroupMapping.group_name.in_(effective_groups),
                IdpGroupMapping.status == "published",
                or_(
                    IdpGroupMapping.program_id.is_(None),
                    Program.status == "active",
                ),
                or_(
                    IdpGroupMapping.cohort_id.is_(None),
                    Cohort.status == "active",
                ),
                or_(
                    IdpGroupMapping.team_id.is_(None),
                    Team.status == "active",
                ),
            )
        ).scalars().all()

        for mapping in mapped_rows:
            grants.append(
                ScopeGrant(
                    grant_id=mapping.id,
                    institution_id=mapping.institution_id,
                    role=mapping.role,
                    program_id=mapping.program_id,
                    cohort_id=mapping.cohort_id,
                    team_id=mapping.team_id,
                )
            )

    return EffectiveAccess(user_id, institution_id, tuple(grants))


def scope_allows(
    access: EffectiveAccess,
    *,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    team_id: str | None = None,
    required_roles: set[str] | None = None,
) -> bool:
    """Check whether a current grant covers the exact requested scope."""

    if institution_id != access.institution_id:
        return False

    for grant in access.grants:
        if required_roles is not None and grant.role not in required_roles:
            continue

        program_matches = (
            grant.program_id is None or grant.program_id == program_id
        )
        cohort_matches = (
            grant.cohort_id is None or grant.cohort_id == cohort_id
        )
        team_matches = grant.team_id is None or grant.team_id == team_id

        if program_matches and cohort_matches and team_matches:
            return True

    return False


def require_scope_access(
    access: EffectiveAccess,
    *,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    team_id: str | None = None,
    required_roles: set[str] | None = None,
) -> None:
    """Raise an authorization error when the requested scope is not covered."""

    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        team_id=team_id,
        required_roles=required_roles,
    ):
        raise AccessDenied(
            "The current identity is not authorized for this scope."
        )


def apply_scope_filter(statement, model, access: EffectiveAccess):
    """Apply institution/program/cohort/team filtering; deny unsupported scopes."""

    if not hasattr(model, "institution_id"):
        raise ValueError("Scoped models must expose institution_id.")

    conditions = []
    program_column = getattr(model, "program_id", None)
    cohort_column = getattr(model, "cohort_id", None)
    team_column = getattr(model, "team_id", None)

    for grant in access.grants:
        if grant.institution_id != access.institution_id:
            continue

        parts = [model.institution_id == access.institution_id]

        if grant.program_id is not None:
            if program_column is None:
                continue
            parts.append(program_column == grant.program_id)

        if grant.cohort_id is not None:
            if cohort_column is None:
                continue
            parts.append(cohort_column == grant.cohort_id)

        if grant.team_id is not None:
            if team_column is None:
                continue
            parts.append(team_column == grant.team_id)

        conditions.append(and_(*parts))

    if not conditions:
        return statement.where(false())

    return statement.where(or_(*conditions))

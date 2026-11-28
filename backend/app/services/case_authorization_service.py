"""Role-specific, database-level visibility rules for support cases."""

from sqlalchemy import and_, false, or_, select

from backend.app.models.cases import SupportCase
from backend.app.models.learners import Enrollment
from backend.app.services.scope_service import EffectiveAccess


CASE_VIEW_ROLES = {
    "counselor",
    "program_owner",
    "academic_operations_manager",
}


def apply_case_visibility_filter(statement, access: EffectiveAccess):
    """Restrict case rows using current role, program, cohort, and team scope.

    Cohort membership is resolved through the case's enrollment. A cohort
    grant never becomes a program-wide grant when filtering support cases.
    """

    conditions = []
    user_id = str(access.user_id)

    for grant in access.grants:
        if grant.institution_id != access.institution_id:
            continue

        if grant.role not in CASE_VIEW_ROLES:
            continue

        base = [SupportCase.institution_id == access.institution_id]

        if grant.program_id is not None:
            base.append(SupportCase.program_id == grant.program_id)

        if grant.cohort_id is not None:
            matching_enrollment = (
                select(Enrollment.id)
                .where(
                    Enrollment.id == SupportCase.enrollment_id,
                    Enrollment.institution_id == SupportCase.institution_id,
                    Enrollment.program_id == SupportCase.program_id,
                    Enrollment.cohort_id == grant.cohort_id,
                )
                .exists()
            )
            base.append(matching_enrollment)

        if grant.role == "counselor":
            counselor_conditions = [
                SupportCase.assignee_id == user_id
            ]

            if grant.team_id is not None:
                counselor_conditions.append(
                    SupportCase.team_id == grant.team_id
                )

            conditions.append(and_(*base, or_(*counselor_conditions)))

        elif grant.role == "program_owner":
            if grant.program_id is None:
                continue

            if grant.team_id is not None:
                base.append(SupportCase.team_id == grant.team_id)

            conditions.append(and_(*base))

        elif grant.role == "academic_operations_manager":
            if grant.program_id is None and grant.team_id is None:
                continue

            if grant.team_id is not None:
                base.append(SupportCase.team_id == grant.team_id)

            conditions.append(and_(*base))

    if not conditions:
        return statement.where(false())

    return statement.where(or_(*conditions))


def case_action_allowed(
    session,
    access: EffectiveAccess,
    case: SupportCase,
    *,
    action: str,
    actor_id: str,
    target_team_id: str | None = None,
    target_assignee_id: str | None = None,
) -> bool:
    """Check mutation authority independently from case visibility."""

    from backend.app.models.learners import Enrollment

    enrollment = session.execute(
        select(Enrollment).where(
            Enrollment.id == case.enrollment_id,
            Enrollment.institution_id == case.institution_id,
            Enrollment.program_id == case.program_id,
        )
    ).scalar_one_or_none()

    if enrollment is None:
        return False

    for grant in access.grants:
        if grant.institution_id != case.institution_id:
            continue
        if grant.program_id not in (None, case.program_id):
            continue
        if grant.cohort_id not in (None, enrollment.cohort_id):
            continue

        # Managers can assign within their delegated program/team scope.
        if action == "assign" and grant.role == "academic_operations_manager":
            if grant.team_id is not None and target_team_id != grant.team_id:
                continue
            return True

        # A counselor may accept an unassigned case for themselves.
        if action == "assign" and grant.role == "counselor":
            if (
                case.status == "new"
                and target_assignee_id == actor_id
                and target_team_id is None
            ):
                return True

        # Individual case work belongs to the assigned counselor
        # or a counselor with an explicit grant for the case's team.
        if action in {"start", "resolve", "reopen", "follow_up"}:
            if grant.role != "counselor":
                continue

            assigned_to_actor = case.assignee_id == actor_id
            permitted_team = (
                grant.team_id is not None
                and case.team_id == grant.team_id
            )

            if assigned_to_actor or permitted_team:
                return True

    return False

"""Authenticated, institution-scoped case API."""

import base64
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.models.cases import SupportCase
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.proposals import ProposalApproval, ProposalApprovalTarget
from backend.app.models.findings import FindingRevision, FindingMembership
from backend.app.models.access import AccessGrant, UserIdentity

from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorFeedHealth,
    ConnectorQuarantineRecord,
    SupportPolicyRun,
)
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.services.idempotency_service import (
    IdempotencyConflict,
    execute_idempotent,
)
from backend.app.models.learning_events import Connector
from backend.app.models.learners import Enrollment
from backend.app.services.scope_service import scope_allows
from backend.app.services.csv_import_service import (
    CSVImportValidationError,
    preview_learner_csv,
    import_learner_rows,
)
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user
from backend.app.services.scope_service import resolve_effective_access
from backend.app.services.case_authorization_service import (
    apply_case_visibility_filter,
    case_action_allowed,
)
from backend.app.services.case_service import (
    ActiveCaseConflict,
    CaseNotFound,
    CaseRevisionConflict,
    CaseValidationError,
    InvalidCaseTransition,
    create_support_case,
    apply_case_action,
    create_follow_up,
    update_follow_up,
)

from backend.app.services.access_service import (
    AccessDenied,
    AccessValidationError,
    preview_access_grant,
    create_access_grant,
)

from backend.app.services.proposal_approval_service import (
    ProposalApprovalError,
    approve_proposal,
)

router = APIRouter(prefix="/api/v1", tags=["P1 Case Operations"])


class AccessGrantPreviewCommand(BaseModel):
    institution_id: UUID
    user_id: UUID
    role: str = Field(min_length=1, max_length=60)
    program_id: UUID | None = None
    cohort_id: UUID | None = None
    team_id: str | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=1000)



class CaseCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    enrollment_id: UUID
    concern: str = Field(min_length=1, max_length=200)
    due_at: datetime | None = None


class CaseAction(BaseModel):
    institution_id: UUID
    program_id: UUID
    expected_revision: int = Field(ge=1)
    action: str
    team_id: str | None = None
    assignee_id: str | None = None
    reason: str | None = None
    disposition: str | None = None
    follow_up_title: str | None = None
    follow_up_owner_id: str | None = None
    follow_up_due_at: datetime | None = None


def _access(session, principal, institution_id):
    access = resolve_effective_access(
        session, user_id=principal.user_id, institution_id=institution_id
    )
    if not access.grants:
        raise HTTPException(404, "Resource not found.")
    return access



@router.get("/context")
def get_workspace_context(
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Return academic choices permitted by the user's active access grants."""

    grants = session.execute(
        select(AccessGrant).where(
            AccessGrant.user_id == principal.user_id,
            AccessGrant.status == "active",
        )
    ).scalars().all()

    institution_ids = {grant.institution_id for grant in grants}
    institutions = session.execute(
        select(Institution).where(
            Institution.id.in_(institution_ids),
            Institution.status == "active",
        ).order_by(Institution.name)
    ).scalars().all() if institution_ids else []

    result = []

    for institution in institutions:
        access = resolve_effective_access(
            session,
            user_id=principal.user_id,
            institution_id=institution.id,
        )
        if not access.grants:
            continue

        scoped_grants = list(access.grants)
        all_programs = any(g.program_id is None for g in scoped_grants)
        allowed_program_ids = {
            g.program_id for g in scoped_grants if g.program_id is not None
        }

        program_query = select(Program).where(
            Program.institution_id == institution.id,
            Program.status == "active",
        )
        if not all_programs:
            if not allowed_program_ids:
                continue
            program_query = program_query.where(
                Program.id.in_(allowed_program_ids)
            )

        programs = session.execute(
            program_query.order_by(Program.name)
        ).scalars().all()

        program_results = []

        for program in programs:
            matching_grants = [
                g for g in scoped_grants
                if g.program_id is None or g.program_id == program.id
            ]

            all_cohorts = any(g.cohort_id is None for g in matching_grants)
            allowed_cohort_ids = {
                g.cohort_id for g in matching_grants
                if g.cohort_id is not None
            }

            cohort_query = select(Cohort).where(
                Cohort.institution_id == institution.id,
                Cohort.program_id == program.id,
                Cohort.status == "active",
            )

            if not all_cohorts:
                if not allowed_cohort_ids:
                    cohorts = []
                else:
                    cohort_query = cohort_query.where(
                        Cohort.id.in_(allowed_cohort_ids)
                    )
                    cohorts = session.execute(
                        cohort_query.order_by(Cohort.name)
                    ).scalars().all()
            else:
                cohorts = session.execute(
                    cohort_query.order_by(Cohort.name)
                ).scalars().all()

            program_results.append({
                "id": str(program.id),
                "name": program.name,
                "cohorts": [
                    {
                        "id": str(cohort.id),
                        "name": cohort.name,
                        "academic_year": cohort.academic_year,
                    }
                    for cohort in cohorts
                ],
            })

        result.append({
            "id": str(institution.id),
            "name": institution.name,
            "programs": program_results,
        })

    return {"institutions": result}


def _case_json(case):
    return {
        "id": str(case.id),
        "institution_id": str(case.institution_id),
        "program_id": str(case.program_id),
        "enrollment_id": str(case.enrollment_id),
        "concern": case.concern,
        "status": case.status,
        "team_id": case.team_id,
        "assignee_id": case.assignee_id,
        "revision": case.revision,
        "due_at": case.due_at.isoformat() if case.due_at else None,
        "created_at": case.created_at.isoformat(),
        "updated_at": case.updated_at.isoformat(),
    }


def _map_error(exc):
    if isinstance(exc, IdempotencyConflict):
        raise HTTPException(409, str(exc))
    if isinstance(exc, CaseRevisionConflict):
        raise HTTPException(409, "Case revision conflict.")
    if isinstance(exc, ActiveCaseConflict):
        raise HTTPException(409, "An active case already exists.")
    if isinstance(exc, CaseNotFound):
        raise HTTPException(404, "Resource not found.")
    if isinstance(exc, InvalidCaseTransition):
        raise HTTPException(422, "Invalid case transition.")
    if isinstance(exc, CaseValidationError):
        raise HTTPException(422, "Invalid case command.")
    raise exc


class FollowUpUpdate(BaseModel):
    institution_id: UUID
    program_id: UUID
    expected_revision: int = Field(ge=1)
    status: str
    owner_id: str | None = None
    due_at: datetime | None = None


class LearnerCSVPreview(BaseModel):
    connector_key: str = Field(min_length=1, max_length=100)
    csv_content: str = Field(min_length=1, max_length=2_000_000)


@router.post("/imports/learners/preview")
def preview_learner_import(
    institution_id: UUID,
    payload: LearnerCSVPreview,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    access = _access(session, principal, institution_id)

    permitted = any(
        grant.role in {
            "access_administrator",
            "academic_operations_manager",
        }
        for grant in access.grants
    )
    if not permitted:
        raise HTTPException(403, "You are not permitted to preview imports.")

    try:
        result = preview_learner_csv(
            session,
            institution_id=institution_id,
            connector_key=payload.connector_key,
            csv_content=payload.csv_content,
        )
    except CSVImportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc

    required_roles = {
        "access_administrator",
        "academic_operations_manager",
    }

    for row in result["rows"]:
        if not row["valid"]:
            continue

        allowed = scope_allows(
            access,
            institution_id=institution_id,
            program_id=UUID(row["program_id"]),
            cohort_id=UUID(row["cohort_id"]),
            required_roles=required_roles,
        )
        if not allowed:
            row["valid"] = False
            row["errors"].append(
                "The current identity is not authorized for this program/cohort."
            )
            result["invalid_rows"] += 1
            result["valid_rows"] -= 1
            result["errors"].append({
                "row_number": row["row_number"],
                "errors": row["errors"],
            })

    return result




@router.post("/imports/learners", status_code=200)
def import_learners(
    institution_id: UUID,
    payload: LearnerCSVPreview,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Import learners after locking and rechecking current authorization."""
    required_roles = {
        "access_administrator",
        "academic_operations_manager",
    }

    access = _access(session, principal, institution_id)
    if not any(grant.role in required_roles for grant in access.grants):
        raise HTTPException(403, "You are not permitted to import learners.")

    try:
        result = preview_learner_csv(
            session,
            institution_id=institution_id,
            connector_key=payload.connector_key,
            csv_content=payload.csv_content,
        )
    except CSVImportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc

    try:
        session.rollback()

        with session.begin():
            identity = session.execute(
                select(UserIdentity).where(
                    UserIdentity.id == principal.user_id,
                    UserIdentity.status == "active",
                ).with_for_update()
            ).scalar_one_or_none()

            if identity is None:
                raise HTTPException(
                    403, "The current identity is no longer active."
                )

            session.execute(
                select(AccessGrant).where(
                    AccessGrant.institution_id == institution_id,
                    AccessGrant.user_id == principal.user_id,
                    AccessGrant.status == "active",
                ).order_by(AccessGrant.id).with_for_update()
            ).scalars().all()

            access = resolve_effective_access(
                session,
                user_id=principal.user_id,
                institution_id=institution_id,
            )

            if not any(
                grant.role in required_roles for grant in access.grants
            ):
                raise HTTPException(
                    403, "Import permission is no longer available."
                )

            for row in result["rows"]:
                if not row["valid"]:
                    continue

                allowed = scope_allows(
                    access,
                    institution_id=institution_id,
                    program_id=UUID(row["program_id"]),
                    cohort_id=UUID(row["cohort_id"]),
                    required_roles=required_roles,
                )
                if not allowed:
                    row["valid"] = False
                    row["errors"].append(
                        "The current identity is not authorized for this program/cohort."
                    )
                    result["valid_rows"] -= 1
                    result["invalid_rows"] += 1
                    result["errors"].append({
                        "row_number": row["row_number"],
                        "errors": row["errors"],
                    })

            imported = import_learner_rows(
                session,
                institution_id=institution_id,
                connector_key=payload.connector_key,
                rows=result["rows"],
            )

        return imported

    except CSVImportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc



def _encode_case_cursor(case):
    payload = {
        "created_at": case.created_at.isoformat(),
        "id": str(case.id),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_case_cursor(cursor):
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(
            base64.urlsafe_b64decode(padded.encode("ascii"))
        )
        created_at = datetime.fromisoformat(payload["created_at"])
        case_id = UUID(payload["id"])
        if not isinstance(payload, dict):
            raise ValueError("Invalid cursor payload.")
        return created_at, case_id
    except Exception as exc:
        raise HTTPException(400, "Invalid pagination cursor.") from exc


@router.get("/cases")
def list_cases(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    status: str | None = None,
    as_of: datetime | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = Query(default=None, min_length=1, max_length=1000),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    access = _access(session, principal, institution_id)
    statement = select(SupportCase).where(
        SupportCase.institution_id == institution_id
    )
    statement = apply_case_visibility_filter(statement, access)

    if program_id:
        statement = statement.where(SupportCase.program_id == program_id)
    if cohort_id is not None:
        statement = statement.where(
            SupportCase.enrollment_id.in_(
                select(Enrollment.id).where(
                    Enrollment.institution_id == institution_id,
                    Enrollment.program_id == SupportCase.program_id,
                    Enrollment.cohort_id == cohort_id,
                )
            )
        )
    if status:
        statement = statement.where(SupportCase.status == status)
    if as_of:
        statement = statement.where(SupportCase.created_at <= as_of)

    if cursor:
        cursor_created_at, cursor_id = _decode_case_cursor(cursor)
        statement = statement.where(
            or_(
                SupportCase.created_at < cursor_created_at,
                and_(
                    SupportCase.created_at == cursor_created_at,
                    SupportCase.id < cursor_id,
                ),
            )
        )

    fetched = session.execute(
        statement.order_by(
            SupportCase.created_at.desc(),
            SupportCase.id.desc(),
        ).limit(limit + 1)
    ).scalars().all()

    has_more = len(fetched) > limit
    rows = fetched[:limit]
    next_cursor = _encode_case_cursor(rows[-1]) if has_more and rows else None

    return {
        "items": [_case_json(case) for case in rows],
        "count": len(rows),
        "as_of": as_of.isoformat() if as_of else None,
        "next_cursor": next_cursor,
        "scope_rechecked": True,
    }


@router.post("/cases", status_code=201)
def create_case(
    payload: CaseCreate,
    response: Response,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
    x_request_id: str | None = Header(default=None),
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
):
    def authorize_case_creation():
        identity = session.execute(
            select(UserIdentity)
            .where(
                UserIdentity.id == principal.user_id,
                UserIdentity.status == "active",
            )
            .with_for_update()
        ).scalar_one_or_none()

        if identity is None:
            raise HTTPException(404, "Resource not found.")

        session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.user_id == principal.user_id,
                AccessGrant.institution_id == payload.institution_id,
                AccessGrant.status == "active",
            )
            .with_for_update()
        ).scalars().all()

        access = resolve_effective_access(
            session,
            user_id=principal.user_id,
            institution_id=payload.institution_id,
        )

        enrollment = session.execute(
            select(Enrollment).where(
                Enrollment.id == payload.enrollment_id,
                Enrollment.institution_id == payload.institution_id,
                Enrollment.program_id == payload.program_id,
            )
        ).scalar_one_or_none()

        if enrollment is None:
            raise HTTPException(404, "Resource not found.")

        allowed = scope_allows(
            access,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            cohort_id=enrollment.cohort_id,
            required_roles={
                "counselor",
                "program_owner",
                "academic_operations_manager",
            },
        )

        if not allowed:
            raise HTTPException(404, "Resource not found.")

    try:
        status_code, body, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation="case:create",
            key=idempotency_key,
            request_payload=payload.model_dump(mode="json"),
            precondition=authorize_case_creation,
            callback=lambda: (
                201,
                _case_json(create_support_case(
                    session,
                    institution_id=payload.institution_id,
                    program_id=payload.program_id,
                    enrollment_id=payload.enrollment_id,
                    concern=payload.concern,
                    actor_id=str(principal.user_id),
                    due_at=payload.due_at,
                    correlation_id=UUID(request.state.request_id),
                )),
            ),
        )
    except HTTPException:
        raise
    except Exception as exc:
        _map_error(exc)

    response.status_code = status_code
    response.headers["X-Request-ID"] = x_request_id or str(uuid4())
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    return body


@router.post("/cases/{case_id}/actions")
def case_action(
    case_id: UUID,
    payload: CaseAction,
    response: Response,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
    x_request_id: str | None = Header(default=None),
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
):
    access = _access(session, principal, payload.institution_id)

    # Check current visibility before applying a mutation.
    visible = session.execute(
        apply_case_visibility_filter(
            select(SupportCase).where(
                SupportCase.id == case_id,
                SupportCase.program_id == payload.program_id,
            ),
            access,
        )
    ).scalar_one_or_none()

    if visible is None:
        raise HTTPException(404, "Resource not found.")

    # A visible case with an outdated revision is a conflict, even if
    # the concurrent winning action has since changed its allowed state.
    if visible.revision != payload.expected_revision:
        raise HTTPException(
            409,
            "Case revision conflict; refresh and retry.",
        )

    if not case_action_allowed(
        session,
        access,
        visible,
        action=payload.action,
        actor_id=str(principal.user_id),
        target_team_id=payload.team_id,
        target_assignee_id=payload.assignee_id,
    ):
        raise HTTPException(403, "You are not permitted to perform this case action.")

    # Finish authorization reads before starting the case write transaction.
    session.rollback()

    def perform_action():
        if payload.action == "follow_up":
            if not payload.follow_up_title:
                raise HTTPException(422, "Follow-up title is required.")
            result = create_follow_up(
                session,
                case_id=case_id,
                institution_id=payload.institution_id,
                program_id=payload.program_id,
                expected_revision=payload.expected_revision,
                title=payload.follow_up_title,
                actor_id=str(principal.user_id),
                owner_id=payload.follow_up_owner_id,
                due_at=payload.follow_up_due_at,
                correlation_id=UUID(request.state.request_id),
            )
            return 200, {
                "follow_up_id": str(result.id),
                "status": result.status,
                "revision": result.revision,
            }

        case = apply_case_action(
            session,
            case_id=case_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            expected_revision=payload.expected_revision,
            action=payload.action,
            actor_id=str(principal.user_id),
            team_id=payload.team_id,
            assignee_id=payload.assignee_id,
            reason=payload.reason,
            disposition=payload.disposition,
            correlation_id=UUID(request.state.request_id),
        )
        return 200, _case_json(case)

    try:
        status_code, response_data, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation=f"case:{case_id}:action",
            key=idempotency_key,
            request_payload={
                "case_id": str(case_id),
                **payload.model_dump(mode="json"),
            },
            callback=perform_action,
        )
    except HTTPException:
        raise
    except Exception as exc:
        _map_error(exc)

    response.status_code = status_code
    response.headers["X-Request-ID"] = x_request_id or str(uuid4())
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    return response_data


def _visible_enrollment_statement(access):
    """Return enrollment IDs visible under current program/cohort/team grants."""
    from sqlalchemy import and_, or_, select
    from backend.app.models.learners import Enrollment

    conditions = []

    for grant in access.grants:
        if grant.role == "counselor":
            visible_cases = apply_case_visibility_filter(
                select(SupportCase.enrollment_id).where(
                    SupportCase.institution_id == access.institution_id
                ),
                access,
            )
            conditions.append(Enrollment.id.in_(visible_cases))
            continue

        if grant.role not in {
            "program_owner", "academic_operations_manager"
        }:
            continue

        parts = [
            Enrollment.institution_id == access.institution_id
        ]

        if grant.program_id is not None:
            parts.append(Enrollment.program_id == grant.program_id)

        if grant.cohort_id is not None:
            parts.append(Enrollment.cohort_id == grant.cohort_id)

        if grant.team_id is not None:
            team_cases = select(SupportCase.enrollment_id).where(
                SupportCase.institution_id == access.institution_id,
                SupportCase.team_id == grant.team_id,
            )
            if grant.program_id is not None:
                team_cases = team_cases.where(
                    SupportCase.program_id == grant.program_id
                )
            parts.append(Enrollment.id.in_(team_cases))

        if grant.program_id is not None or grant.team_id is not None:
            conditions.append(and_(*parts))

    statement = select(Enrollment.id).where(
        Enrollment.institution_id == access.institution_id
    )

    if not conditions:
        return statement.where(False)

    return statement.where(or_(*conditions))


def _visible_signal_statement(access):
    """Return signals visible to program/cohort owners and case counselors."""
    from sqlalchemy import and_, or_, select
    from backend.app.models.signals import Signal

    visible_enrollments = _visible_enrollment_statement(access)
    conditions = [
        Signal.enrollment_id.in_(visible_enrollments)
    ]

    for grant in access.grants:
        if grant.role not in {
            "program_owner", "academic_operations_manager"
        }:
            continue

        parts = [
            Signal.institution_id == access.institution_id
        ]

        if grant.program_id is not None:
            parts.append(Signal.program_id == grant.program_id)

        if grant.cohort_id is not None:
            parts.append(Signal.cohort_id == grant.cohort_id)

        if grant.program_id is not None or grant.cohort_id is not None:
            conditions.append(and_(*parts))

    return select(Signal).where(
        Signal.institution_id == access.institution_id,
        or_(*conditions),
    )


@router.get("/operations/summary")
def operations_summary(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from sqlalchemy import func, select
    from backend.app.models.cases import FollowUp
    from backend.app.models.signals import Signal

    access = _access(session, principal, institution_id)
    visible_enrollments = _visible_enrollment_statement(access)

    if program_id is not None:
        visible_enrollments = visible_enrollments.where(
            Enrollment.program_id == program_id
        )
    if cohort_id is not None:
        visible_enrollments = visible_enrollments.where(
            Enrollment.cohort_id == cohort_id
        )

    visible_cases = apply_case_visibility_filter(
        select(SupportCase.id).where(
            SupportCase.institution_id == institution_id,
            SupportCase.enrollment_id.in_(visible_enrollments),
        ),
        access,
    )
    visible_signals = (
        _visible_signal_statement(access)
        .where(Signal.enrollment_id.in_(visible_enrollments))
        .subquery()
    )

    learner_count = session.scalar(
        select(func.count(func.distinct(Enrollment.learner_id))).where(
            Enrollment.id.in_(visible_enrollments)
        )
    ) or 0

    active_enrollment_count = session.scalar(
        select(func.count()).select_from(Enrollment).where(
            Enrollment.id.in_(visible_enrollments),
            Enrollment.status == "active",
        )
    ) or 0

    open_case_count = session.scalar(
        select(func.count()).select_from(SupportCase).where(
            SupportCase.id.in_(visible_cases),
            SupportCase.status != "resolved",
        )
    ) or 0

    signal_count = session.scalar(
        select(func.count()).select_from(visible_signals)
    ) or 0

    open_follow_up_count = session.scalar(
        select(func.count()).select_from(FollowUp).where(
            FollowUp.case_id.in_(visible_cases),
            FollowUp.status.in_(["open", "in_progress"]),
        )
    ) or 0

    return {
        "institution_id": str(institution_id),
        "learners": learner_count,
        "active_enrollments": active_enrollment_count,
        "open_cases": open_case_count,
        "signals": signal_count,
        "open_follow_ups": open_follow_up_count,
        "scope_rechecked": True,
    }


@router.get("/learners")
def list_learners(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from sqlalchemy import select
    from backend.app.models.learners import Learner, Enrollment

    access = _access(session, principal, institution_id)
    visible_enrollments = _visible_enrollment_statement(access)

    statement = (
        select(Learner, Enrollment)
        .join(
            Enrollment,
            and_(
                Enrollment.learner_id == Learner.id,
                Enrollment.institution_id == Learner.institution_id,
            ),
        )
        .where(
            Learner.institution_id == institution_id,
            Enrollment.id.in_(visible_enrollments),
        )
    )

    if program_id is not None:
        statement = statement.where(Enrollment.program_id == program_id)

    if cohort_id is not None:
        statement = statement.where(Enrollment.cohort_id == cohort_id)

    if status is not None:
        statement = statement.where(Learner.status == status)

    rows = session.execute(
        statement.order_by(
            Enrollment.created_at.desc(),
            Enrollment.id.desc(),
        ).limit(limit)
    ).all()

    return {
        "items": [
            {
                "learner_id": str(learner.id),
                "learner_status": learner.status,
                "enrollment_id": str(enrollment.id),
                "program_id": str(enrollment.program_id),
                "cohort_id": str(enrollment.cohort_id),
                "enrollment_status": enrollment.status,
                "start_at": enrollment.start_at.isoformat(),
                "end_at": (
                    enrollment.end_at.isoformat()
                    if enrollment.end_at else None
                ),
                "enrollment_revision": enrollment.revision,
            }
            for learner, enrollment in rows
        ],
        "count": len(rows),
        "limit": limit,
        "scope_rechecked": True,
    }


@router.get("/learners/export")
def export_learners(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    status: str | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Export only learner rows visible under the caller's current grants."""
    import csv
    from io import StringIO
    from sqlalchemy import select
    from backend.app.models.learners import Learner, Enrollment

    access = _access(session, principal, institution_id)
    visible_enrollments = _visible_enrollment_statement(access)

    statement = (
        select(Learner, Enrollment)
        .join(
            Enrollment,
            and_(
                Enrollment.learner_id == Learner.id,
                Enrollment.institution_id == Learner.institution_id,
            ),
        )
        .where(
            Learner.institution_id == institution_id,
            Enrollment.id.in_(visible_enrollments),
        )
    )
    if program_id is not None:
        statement = statement.where(Enrollment.program_id == program_id)
    if cohort_id is not None:
        statement = statement.where(Enrollment.cohort_id == cohort_id)
    if status is not None:
        statement = statement.where(Learner.status == status)

    rows = session.execute(
        statement.order_by(
            Enrollment.created_at.desc(),
            Enrollment.id.desc(),
        ).limit(10000)
    ).all()

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "learner_id",
        "learner_status",
        "enrollment_id",
        "program_id",
        "cohort_id",
        "enrollment_status",
        "start_at",
        "end_at",
        "enrollment_revision",
    ])
    for learner, enrollment in rows:
        writer.writerow([
            str(learner.id),
            learner.status,
            str(enrollment.id),
            str(enrollment.program_id),
            str(enrollment.cohort_id),
            enrollment.status,
            enrollment.start_at.isoformat(),
            enrollment.end_at.isoformat() if enrollment.end_at else "",
            enrollment.revision,
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="learners.csv"',
            "X-Export-Count": str(len(rows)),
            "X-Scope-Rechecked": "true",
        },
    )


@router.get("/learners/{learner_id}")
def learner_profile(
    learner_id: UUID,
    institution_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from sqlalchemy import select
    from backend.app.models.learners import Learner, Enrollment
    from backend.app.models.learning_events import LearningEvent, LearningEventRevision
    from backend.app.models.signals import Signal

    access = _access(session, principal, institution_id)
    visible_enrollments = _visible_enrollment_statement(access)

    learner = session.execute(
        select(Learner).where(
            Learner.id == learner_id,
            Learner.institution_id == institution_id,
        )
    ).scalar_one_or_none()

    if learner is None:
        raise HTTPException(404, "Resource not found.")

    enrollments = session.execute(
        select(Enrollment).where(
            Enrollment.learner_id == learner_id,
            Enrollment.institution_id == institution_id,
            Enrollment.id.in_(visible_enrollments),
        ).order_by(Enrollment.created_at.desc())
    ).scalars().all()

    if not enrollments:
        raise HTTPException(404, "Resource not found.")

    enrollment_ids = [item.id for item in enrollments]

    signals = session.execute(
        select(Signal).where(
            Signal.institution_id == institution_id,
            Signal.enrollment_id.in_(enrollment_ids),
        ).order_by(Signal.measured_at.desc())
    ).scalars().all()

    events = session.execute(
        select(LearningEvent).where(
            LearningEvent.institution_id == institution_id,
            LearningEvent.enrollment_id.in_(enrollment_ids),
        ).order_by(LearningEvent.created_at.desc()).limit(50)
    ).scalars().all()

    event_ids = [event.id for event in events]
    revisions = []
    if event_ids:
        revisions = session.execute(
            select(LearningEventRevision).where(
                LearningEventRevision.institution_id == institution_id,
                LearningEventRevision.learning_event_id.in_(event_ids),
            ).order_by(LearningEventRevision.occurred_at.desc()).limit(100)
        ).scalars().all()

    return {
        "learner": {
            "id": str(learner.id),
            "status": learner.status,
            "created_at": learner.created_at.isoformat(),
            "updated_at": learner.updated_at.isoformat(),
        },
        "enrollments": [
            {
                "id": str(item.id),
                "program_id": str(item.program_id),
                "cohort_id": str(item.cohort_id),
                "status": item.status,
                "revision": item.revision,
                "start_at": item.start_at.isoformat(),
                "end_at": item.end_at.isoformat() if item.end_at else None,
            }
            for item in enrollments
        ],
        "signals": [
            {
                "id": str(item.id),
                "concern": item.concern,
                "measured_at": item.measured_at.isoformat(),
                "coverage_status": item.coverage_status,
                "policy_revision": item.policy_revision,
                "evidence_references": item.evidence_references,
            }
            for item in signals
        ],
        "learning_events": [
            {
                "id": str(item.id),
                "external_event_id": item.external_event_id,
                "latest_revision": item.latest_revision,
                "created_at": item.created_at.isoformat(),
            }
            for item in events
        ],
        "learning_event_revisions": [
            {
                "id": str(item.id),
                "learning_event_id": str(item.learning_event_id),
                "revision": item.revision,
                "kind": item.kind,
                "occurred_at": item.occurred_at.isoformat(),
                "received_at": item.received_at.isoformat(),
                "provenance": item.provenance,
            }
            for item in revisions
        ],
        "scope_rechecked": True,
    }


@router.get("/findings")
def list_findings(
    institution_id: UUID,
    program_id: UUID | None = None,
    coverage_status: str | None = None,
    limit: int = Query(100, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from sqlalchemy import select
    from backend.app.models.signals import Signal

    access = _access(session, principal, institution_id)
    statement = _visible_signal_statement(access)

    if program_id is not None:
        statement = statement.where(Signal.program_id == program_id)

    if coverage_status is not None:
        statement = statement.where(
            Signal.coverage_status == coverage_status
        )

    rows = session.execute(
        statement.order_by(
            Signal.measured_at.desc(),
            Signal.id.desc(),
        ).limit(limit)
    ).scalars().all()

    revisions_by_signal = {}
    if rows:
        revisions = session.execute(
            select(FindingRevision).where(
                FindingRevision.institution_id == institution_id,
                FindingRevision.program_id.in_(
                    {item.program_id for item in rows}
                ),
                FindingRevision.triggering_signal_id.in_(
                    [item.id for item in rows]
                ),
            ).order_by(FindingRevision.revision.desc())
        ).scalars().all()

        for revision_record in revisions:
            key = (
                revision_record.program_id,
                revision_record.triggering_signal_id,
            )
            revisions_by_signal.setdefault(key, revision_record)

    return {
        "items": [
            {
                "id": str(item.id),
                "finding_id": (
                    str(revisions_by_signal[(item.program_id, item.id)].finding_id)
                    if (item.program_id, item.id) in revisions_by_signal
                    else None
                ),
                "revision": (
                    revisions_by_signal[(item.program_id, item.id)].revision
                    if (item.program_id, item.id) in revisions_by_signal
                    else None
                ),
                "program_id": str(item.program_id),
                "enrollment_id": (
                    str(item.enrollment_id) if item.enrollment_id else None
                ),
                "cohort_id": str(item.cohort_id) if item.cohort_id else None,
                "concern": item.concern,
                "measured_at": item.measured_at.isoformat(),
                "coverage_status": item.coverage_status,
                "policy_revision": item.policy_revision,
                "evidence_references": item.evidence_references,
                "source_watermark": item.source_watermark,
            }
            for item in rows
        ],
        "count": len(rows),
        "limit": limit,
        "scope_rechecked": True,
    }


def _follow_up_json(item):
    return {
        "id": str(item.id),
        "institution_id": str(item.institution_id),
        "program_id": str(item.program_id),
        "case_id": str(item.case_id),
        "title": item.title,
        "status": item.status,
        "owner_id": item.owner_id,
        "due_at": item.due_at.isoformat() if item.due_at else None,
        "revision": item.revision,
        "completed_at": (
            item.completed_at.isoformat() if item.completed_at else None
        ),
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
    }


@router.get("/cases/{case_id}/follow-ups")
def list_case_follow_ups(
    case_id: UUID,
    institution_id: UUID,
    program_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from backend.app.models.cases import FollowUp

    access = _access(session, principal, institution_id)
    visible_cases = apply_case_visibility_filter(
        select(SupportCase).where(
            SupportCase.id == case_id,
            SupportCase.institution_id == institution_id,
        ),
        access,
    )
    case = session.execute(visible_cases).scalar_one_or_none()
    if case is None or (
        program_id is not None and case.program_id != program_id
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(FollowUp).where(
            FollowUp.institution_id == institution_id,
            FollowUp.program_id == case.program_id,
            FollowUp.case_id == case_id,
        ).order_by(FollowUp.created_at.desc(), FollowUp.id.desc())
    ).scalars().all()

    return {
        "items": [_follow_up_json(item) for item in rows],
        "count": len(rows),
        "scope_rechecked": True,
    }


@router.patch("/follow-ups/{follow_up_id}")
def patch_follow_up(
    follow_up_id: UUID,
    payload: FollowUpUpdate,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
    x_request_id: str | None = Header(default=None),
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=1, max_length=200
    ),
):
    from backend.app.models.cases import FollowUp

    if payload.status not in {"open", "in_progress", "completed", "cancelled"}:
        raise HTTPException(422, "Invalid follow-up status.")

    access = _access(session, principal, payload.institution_id)
    follow_up = session.execute(
        select(FollowUp).where(
            FollowUp.id == follow_up_id,
            FollowUp.institution_id == payload.institution_id,
            FollowUp.program_id == payload.program_id,
        )
    ).scalar_one_or_none()

    if follow_up is None:
        raise HTTPException(404, "Resource not found.")

    visible_case = session.execute(
        apply_case_visibility_filter(
            select(SupportCase).where(
                SupportCase.id == follow_up.case_id,
                SupportCase.institution_id == payload.institution_id,
                SupportCase.program_id == payload.program_id,
            ),
            access,
        )
    ).scalar_one_or_none()

    if visible_case is None:
        raise HTTPException(404, "Resource not found.")

    if not case_action_allowed(
        session,
        access,
        visible_case,
        action="follow_up",
        actor_id=str(principal.user_id),
    ):
        raise HTTPException(403, "You are not permitted to update this follow-up.")

    session.rollback()

    def perform_update():
        current_access = _access(
            session, principal, payload.institution_id
        )
        current_follow_up = session.execute(
            select(FollowUp).where(
                FollowUp.id == follow_up_id,
                FollowUp.institution_id == payload.institution_id,
                FollowUp.program_id == payload.program_id,
            ).with_for_update()
        ).scalar_one_or_none()

        if current_follow_up is None:
            raise CaseNotFound("Follow-up not found.")

        current_case = session.execute(
            apply_case_visibility_filter(
                select(SupportCase).where(
                    SupportCase.id == current_follow_up.case_id,
                    SupportCase.institution_id == payload.institution_id,
                    SupportCase.program_id == payload.program_id,
                ),
                current_access,
            ).with_for_update()
        ).scalar_one_or_none()

        if current_case is None or not case_action_allowed(
            session,
            current_access,
            current_case,
            action="follow_up",
            actor_id=str(principal.user_id),
        ):
            raise HTTPException(403, "Follow-up permission is no longer available.")

        result = update_follow_up(
            session,
            follow_up_id=follow_up_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            expected_revision=payload.expected_revision,
            status=payload.status,
            owner_id=(
                payload.owner_id
                if "owner_id" in payload.model_fields_set
                else current_follow_up.owner_id
            ),
            due_at=(
                payload.due_at
                if "due_at" in payload.model_fields_set
                else current_follow_up.due_at
            ),
        )
        return 200, _follow_up_json(result)

    try:
        status_code, body, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation=f"follow-up:{follow_up_id}:update",
            key=idempotency_key,
            request_payload={
                "follow_up_id": str(follow_up_id),
                **payload.model_dump(mode="json"),
            },
            callback=perform_update,
        )
    except HTTPException:
        raise
    except Exception as exc:
        _map_error(exc)

    response.status_code = status_code
    response.headers["X-Request-ID"] = x_request_id or str(uuid4())
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    return body


@router.get("/findings/{finding_id}/members")
def finding_members(
    finding_id: UUID,
    institution_id: UUID,
    revision: int = Query(ge=1),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Return revision members intersected with the user's current access."""
    from sqlalchemy import and_, func
    from backend.app.models.findings import FindingMembership
    from backend.app.models.signals import Signal

    access = _access(session, principal, institution_id)

    finding_revision = session.execute(
        select(FindingRevision).where(
            FindingRevision.institution_id == institution_id,
            FindingRevision.finding_id == finding_id,
            FindingRevision.revision == revision,
        )
    ).scalar_one_or_none()

    if finding_revision is None:
        raise HTTPException(404, "Resource not found.")

    allowed_roles = {
        "counselor",
        "program_owner",
        "academic_operations_manager",
    }

    has_scope = any(
        grant.role in allowed_roles
        and (
            grant.program_id is None
            or grant.program_id == finding_revision.program_id
        )
        and (
            grant.cohort_id is None
            or finding_revision.cohort_id is None
            or grant.cohort_id == finding_revision.cohort_id
        )
        for grant in access.grants
    )

    if not has_scope:
        raise HTTPException(404, "Resource not found.")

    signal = session.execute(
        _visible_signal_statement(access).where(
            Signal.id == finding_revision.triggering_signal_id,
            Signal.institution_id == institution_id,
            Signal.program_id == finding_revision.program_id,
        )
    ).scalar_one_or_none()

    if signal is None:
        raise HTTPException(404, "Resource not found.")

    visible_enrollments = _visible_enrollment_statement(access)

    membership_filter = [
        FindingMembership.institution_id == institution_id,
        FindingMembership.program_id == finding_revision.program_id,
        FindingMembership.finding_id == finding_id,
        FindingMembership.finding_revision == revision,
    ]

    if finding_revision.scope_type == "cohort":
        membership_filter.append(
            Enrollment.cohort_id == finding_revision.cohort_id
        )

    total_members = session.scalar(
        select(func.count()).select_from(FindingMembership).join(
            Enrollment,
            and_(
                Enrollment.id == FindingMembership.enrollment_id,
                Enrollment.institution_id == FindingMembership.institution_id,
                Enrollment.program_id == FindingMembership.program_id,
            ),
        ).where(*membership_filter)
    ) or 0

    rows = session.execute(
        select(FindingMembership, Enrollment).join(
            Enrollment,
            and_(
                Enrollment.id == FindingMembership.enrollment_id,
                Enrollment.institution_id == FindingMembership.institution_id,
                Enrollment.program_id == FindingMembership.program_id,
            ),
        ).where(
            *membership_filter,
            Enrollment.id.in_(visible_enrollments),
        ).order_by(Enrollment.id)
    ).all()

    visible_enrollment_ids = [enrollment.id for _, enrollment in rows]

    visible_cases = []
    if visible_enrollment_ids:
        case_statement = select(SupportCase).where(
            SupportCase.institution_id == institution_id,
            SupportCase.program_id == finding_revision.program_id,
            SupportCase.enrollment_id.in_(visible_enrollment_ids),
        )
        case_statement = apply_case_visibility_filter(
            case_statement, access
        )
        visible_cases = session.execute(
            case_statement.order_by(SupportCase.created_at.desc())
        ).scalars().all()

    cases_by_enrollment = {}
    for case in visible_cases:
        cases_by_enrollment.setdefault(case.enrollment_id, []).append({
            "id": str(case.id),
            "status": case.status,
            "concern": case.concern,
            "revision": case.revision,
        })

    members = [
        {
            "enrollment_id": str(enrollment.id),
            "learner_id": str(enrollment.learner_id),
            "enrollment_status": enrollment.status,
            "existing_cases": cases_by_enrollment.get(enrollment.id, []),
        }
        for _, enrollment in rows
    ]

    visible_count = len(members)

    return {
        "finding_id": str(finding_id),
        "revision": finding_revision.revision,
        "program_id": str(finding_revision.program_id),
        "scope_type": finding_revision.scope_type,
        "cohort_id": (
            str(finding_revision.cohort_id)
            if finding_revision.cohort_id else None
        ),
        "snapshot_at": finding_revision.snapshot_at.isoformat(),
        "triggering_signal_id": str(signal.id),
        "evidence_freshness": {
            "measured_at": signal.measured_at.isoformat(),
            "coverage_status": signal.coverage_status,
            "source_watermark": signal.source_watermark,
            "freshness_policy": "not_configured",
        },
        "members": members,
        "visible_count": visible_count,
        "visibility_reduced": visible_count < total_members,
        "scope_rechecked": True,
    }



class ProposalApprovalRequest(BaseModel):
    institution_id: UUID
    program_id: UUID
    expected_revision: int = Field(ge=1)
    selected_target_ids: list[UUID] = Field(min_length=1, max_length=500)


@router.post("/proposals/{proposal_id}/approve")
def approve_proposal_endpoint(
    proposal_id: UUID,
    payload: ProposalApprovalRequest,
    request: Request,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Approve an exact proposal revision and persist its selected targets."""

    def precondition():
        identity = session.execute(
            select(UserIdentity)
            .where(
                UserIdentity.id == principal.user_id,
                UserIdentity.status == "active",
            )
            .with_for_update()
        ).scalar_one_or_none()

        if identity is None:
            raise HTTPException(404, "Resource not found.")

        session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.user_id == principal.user_id,
                AccessGrant.institution_id == payload.institution_id,
                AccessGrant.status == "active",
            )
            .order_by(AccessGrant.id)
            .with_for_update()
        ).scalars().all()

        _access(session, principal, payload.institution_id)

    def perform_approval():
        result = approve_proposal(
            session,
            proposal_id=proposal_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            expected_revision=payload.expected_revision,
            selected_target_ids=payload.selected_target_ids,
            actor_id=principal.user_id,
            correlation_id=getattr(
                request.state, "request_id", uuid4()
            ),
        )
        return 200, result

    session.rollback()

    try:
        status_code, body, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation=f"proposal:{proposal_id}:approve",
            key=idempotency_key,
            request_payload={
                "proposal_id": str(proposal_id),
                **payload.model_dump(mode="json"),
            },
            callback=perform_approval,
            precondition=precondition,
        )
    except ProposalApprovalError as exc:
        raise HTTPException(exc.status_code, str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        _map_error(exc)

    response.status_code = status_code
    response.headers["X-Request-ID"] = str(
        getattr(request.state, "request_id", uuid4())
    )
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    return body



class InterventionCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    approval_id: UUID
    enrollment_id: UUID
    case_id: UUID | None = None
    intervention_type: str = Field(min_length=1, max_length=100)
    consent_status: str
    consent_evidence: dict = Field(default_factory=dict)


class InterventionDeliveryUpdate(BaseModel):
    institution_id: UUID
    program_id: UUID
    delivery_status: str
    provider_correlation_id: str | None = Field(default=None, max_length=200)


@router.post("/interventions", status_code=201)
def create_intervention_endpoint(
    payload: InterventionCreate,
    request: Request,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Record an intervention only for an exact approved target."""
    if payload.consent_status not in {"granted", "not_required"}:
        raise HTTPException(422, "Valid consent is required before intervention.")

    if not payload.intervention_type.strip():
        raise HTTPException(422, "Intervention type is required.")

    def precondition():
        identity = session.execute(
            select(UserIdentity)
            .where(
                UserIdentity.id == principal.user_id,
                UserIdentity.status == "active",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if identity is None:
            raise HTTPException(404, "Resource not found.")

        session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.user_id == principal.user_id,
                AccessGrant.institution_id == payload.institution_id,
                AccessGrant.status == "active",
            )
            .order_by(AccessGrant.id)
            .with_for_update()
        ).scalars().all()

        access = _access(session, principal, payload.institution_id)

        enrollment = session.execute(
            select(Enrollment).where(
                Enrollment.id == payload.enrollment_id,
                Enrollment.institution_id == payload.institution_id,
                Enrollment.program_id == payload.program_id,
            )
        ).scalar_one_or_none()
        if enrollment is None:
            raise HTTPException(404, "Resource not found.")

        case = None
        if payload.case_id is not None:
            case = session.execute(
                select(SupportCase).where(
                    SupportCase.id == payload.case_id,
                    SupportCase.institution_id == payload.institution_id,
                    SupportCase.program_id == payload.program_id,
                    SupportCase.enrollment_id == payload.enrollment_id,
                )
            ).scalar_one_or_none()
            if case is None:
                raise HTTPException(404, "Resource not found.")

        if not scope_allows(
            access,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            cohort_id=enrollment.cohort_id,
            team_id=case.team_id if case else None,
            required_roles={"counselor", "academic_operations_manager"},
        ):
            raise HTTPException(403, "Intervention permission is not available.")

        target = session.execute(
            select(ProposalApprovalTarget).where(
                ProposalApprovalTarget.institution_id == payload.institution_id,
                ProposalApprovalTarget.program_id == payload.program_id,
                ProposalApprovalTarget.approval_id == payload.approval_id,
                ProposalApprovalTarget.enrollment_id == payload.enrollment_id,
            )
        ).scalar_one_or_none()
        if target is None:
            raise HTTPException(404, "Approved target not found.")

        approval = session.execute(
            select(ProposalApproval).where(
                ProposalApproval.id == payload.approval_id,
                ProposalApproval.institution_id == payload.institution_id,
                ProposalApproval.program_id == payload.program_id,
            )
        ).scalar_one_or_none()
        if approval is None:
            raise HTTPException(404, "Approved target not found.")

        if approval.expires_at is not None:
            expiry = approval.expires_at
            if expiry.tzinfo is None:
                from datetime import timezone
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= datetime.now(timezone.utc):
                raise HTTPException(409, "Approval has expired.")

    def perform():
        item = Intervention(
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            approval_id=payload.approval_id,
            enrollment_id=payload.enrollment_id,
            case_id=payload.case_id,
            intervention_type=payload.intervention_type.strip(),
            consent_status=payload.consent_status,
            consent_evidence=payload.consent_evidence,
            command_correlation_id=str(
                getattr(request.state, "request_id", uuid4())
            ),
            delivery_status="pending",
            delivery_detail={},
        )
        session.add(item)
        session.flush()
        return 201, {
            "id": str(item.id),
            "approval_id": str(item.approval_id),
            "enrollment_id": str(item.enrollment_id),
            "case_id": str(item.case_id) if item.case_id else None,
            "intervention_type": item.intervention_type,
            "consent_status": item.consent_status,
            "delivery_status": item.delivery_status,
            "command_correlation_id": item.command_correlation_id,
        }

    session.rollback()
    try:
        status_code, body, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation="intervention:create",
            key=idempotency_key,
            request_payload=payload.model_dump(mode="json"),
            callback=perform,
            precondition=precondition,
        )
    except HTTPException:
        raise
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc))
    response.status_code = status_code
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    response.headers["X-Request-ID"] = str(
        getattr(request.state, "request_id", uuid4())
    )
    return body


@router.patch("/interventions/{intervention_id}/delivery")
def update_intervention_delivery(
    intervention_id: UUID,
    payload: InterventionDeliveryUpdate,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Record safe delivery state without exposing raw provider errors."""
    allowed_transitions = {
        "pending": {"queued", "sent", "cancelled"},
        "queued": {"sent", "failed", "cancelled"},
        "sent": {"delivered", "failed"},
    }
    if payload.delivery_status not in {
        "queued", "sent", "delivered", "failed", "cancelled"
    }:
        raise HTTPException(422, "Invalid delivery status.")

    access = _access(session, principal, payload.institution_id)
    if not any(
        grant.role == "technical_operator"
        and grant.program_id in (None, payload.program_id)
        for grant in access.grants
    ):
        raise HTTPException(403, "Delivery update permission is not available.")

    item = session.execute(
        select(Intervention)
        .where(
            Intervention.id == intervention_id,
            Intervention.institution_id == payload.institution_id,
            Intervention.program_id == payload.program_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(404, "Resource not found.")

    if payload.delivery_status not in allowed_transitions.get(
        item.delivery_status, set()
    ):
        raise HTTPException(409, "Invalid delivery status transition.")

    item.delivery_status = payload.delivery_status
    item.provider_correlation_id = payload.provider_correlation_id
    item.updated_at = datetime.now().astimezone()
    if payload.delivery_status == "delivered":
        item.delivered_at = datetime.now().astimezone()
    session.commit()

    return {
        "id": str(item.id),
        "delivery_status": item.delivery_status,
        "provider_correlation_id": item.provider_correlation_id,
    }



class OutcomeObservationCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    observation_type: str = Field(min_length=1, max_length=100)
    window_start: datetime
    window_end: datetime
    coverage_status: str
    eligible_event_count: int = Field(ge=0)
    qualifying_event_count: int = Field(ge=0)
    measured_value: dict = Field(default_factory=dict)
    evidence: dict = Field(default_factory=dict)


@router.post("/interventions/{intervention_id}/observations", status_code=201)
def create_outcome_observation(
    intervention_id: UUID,
    payload: OutcomeObservationCreate,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Record a scoped observation against a delivered intervention."""
    if payload.window_end < payload.window_start:
        raise HTTPException(422, "Invalid observation window.")
    if payload.coverage_status not in {
        "complete", "partial", "incomplete", "unknown"
    }:
        raise HTTPException(422, "Invalid coverage status.")
    if payload.qualifying_event_count > payload.eligible_event_count:
        raise HTTPException(422, "Qualifying count exceeds eligible count.")
    if not payload.observation_type.strip():
        raise HTTPException(422, "Observation type is required.")

    def precondition():
        identity = session.execute(
            select(UserIdentity)
            .where(
                UserIdentity.id == principal.user_id,
                UserIdentity.status == "active",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if identity is None:
            raise HTTPException(404, "Resource not found.")

        session.execute(
            select(AccessGrant)
            .where(
                AccessGrant.user_id == principal.user_id,
                AccessGrant.institution_id == payload.institution_id,
                AccessGrant.status == "active",
            )
            .order_by(AccessGrant.id)
            .with_for_update()
        ).scalars().all()

        access = _access(session, principal, payload.institution_id)
        row = session.execute(
            select(Intervention, Enrollment, SupportCase)
            .join(
                Enrollment,
                and_(
                    Intervention.enrollment_id == Enrollment.id,
                    Intervention.institution_id == Enrollment.institution_id,
                    Intervention.program_id == Enrollment.program_id,
                ),
            )
            .outerjoin(
                SupportCase,
                and_(
                    Intervention.case_id == SupportCase.id,
                    Intervention.institution_id == SupportCase.institution_id,
                    Intervention.program_id == SupportCase.program_id,
                ),
            )
            .where(
                Intervention.id == intervention_id,
                Intervention.institution_id == payload.institution_id,
                Intervention.program_id == payload.program_id,
            )
            .with_for_update(of=Intervention)
        ).first()

        if row is None:
            raise HTTPException(404, "Resource not found.")

        intervention, enrollment, case = row
        if intervention.delivery_status != "delivered":
            raise HTTPException(409, "Outcome requires a delivered intervention.")

        if not scope_allows(
            access,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            cohort_id=enrollment.cohort_id,
            team_id=case.team_id if case else None,
            required_roles={
                "program_owner", "academic_operations_manager", "counselor"
            },
        ):
            raise HTTPException(403, "Outcome access is not available.")

    def perform():
        item = OutcomeObservation(
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            intervention_id=intervention_id,
            observation_type=payload.observation_type.strip(),
            window_start=payload.window_start,
            window_end=payload.window_end,
            coverage_status=payload.coverage_status,
            eligible_event_count=payload.eligible_event_count,
            qualifying_event_count=payload.qualifying_event_count,
            measured_value=payload.measured_value,
            evidence=payload.evidence,
        )
        session.add(item)
        session.flush()
        return 201, {
            "id": str(item.id),
            "intervention_id": str(item.intervention_id),
            "observation_type": item.observation_type,
            "coverage_status": item.coverage_status,
            "eligible_event_count": item.eligible_event_count,
            "qualifying_event_count": item.qualifying_event_count,
        }

    session.rollback()
    try:
        status_code, body, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation="outcome-observation:create",
            key=idempotency_key,
            request_payload={
                "intervention_id": str(intervention_id),
                **payload.model_dump(mode="json"),
            },
            callback=perform,
            precondition=precondition,
        )
    except HTTPException:
        raise
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc))

    response.status_code = status_code
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    return body


@router.get("/outcomes")
def list_outcomes(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    action: str | None = Query(default=None, max_length=100),
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Return scoped outcome denominators, coverage gaps and measurements."""
    if window_start and window_end and window_start > window_end:
        raise HTTPException(422, "Invalid observation window.")

    access = _access(session, principal, institution_id)
    permitted_roles = {
        "program_owner", "academic_operations_manager", "counselor"
    }

    statement = (
        select(OutcomeObservation, Intervention, Enrollment, SupportCase)
        .join(
            Intervention,
            and_(
                OutcomeObservation.intervention_id == Intervention.id,
                OutcomeObservation.institution_id == Intervention.institution_id,
                OutcomeObservation.program_id == Intervention.program_id,
            ),
        )
        .join(
            Enrollment,
            and_(
                Intervention.enrollment_id == Enrollment.id,
                Intervention.institution_id == Enrollment.institution_id,
                Intervention.program_id == Enrollment.program_id,
            ),
        )
        .outerjoin(
            SupportCase,
            and_(
                Intervention.case_id == SupportCase.id,
                Intervention.institution_id == SupportCase.institution_id,
                Intervention.program_id == SupportCase.program_id,
            ),
        )
        .where(OutcomeObservation.institution_id == institution_id)
    )

    if program_id:
        statement = statement.where(OutcomeObservation.program_id == program_id)
    if action:
        statement = statement.where(Intervention.intervention_type == action)
    if window_start:
        statement = statement.where(OutcomeObservation.window_end >= window_start)
    if window_end:
        statement = statement.where(OutcomeObservation.window_start <= window_end)

    rows = session.execute(statement).all()
    grouped = {}

    for observation, intervention, enrollment, case in rows:
        if cohort_id and enrollment.cohort_id != cohort_id:
            continue
        if not scope_allows(
            access,
            institution_id=institution_id,
            program_id=observation.program_id,
            cohort_id=enrollment.cohort_id,
            team_id=case.team_id if case else None,
            required_roles=permitted_roles,
        ):
            continue

        key = (
            str(observation.program_id),
            str(enrollment.cohort_id),
            intervention.intervention_type,
        )
        group = grouped.setdefault(key, {
            "program_id": key[0],
            "cohort_id": key[1],
            "action": key[2],
            "eligible_denominator": 0,
            "qualifying_count": 0,
            "observation_count": 0,
            "coverage_gaps": 0,
            "coverage_statuses": {},
            "drill_down_key": {
                "program_id": key[0],
                "cohort_id": key[1],
                "action": key[2],
            },
        })
        group["eligible_denominator"] += observation.eligible_event_count
        group["qualifying_count"] += observation.qualifying_event_count
        group["observation_count"] += 1
        if observation.coverage_status != "complete":
            group["coverage_gaps"] += 1
        group["coverage_statuses"][observation.coverage_status] = (
            group["coverage_statuses"].get(observation.coverage_status, 0) + 1
        )

    results = list(grouped.values())
    return {
        "filters": {
            "institution_id": str(institution_id),
            "program_id": str(program_id) if program_id else None,
            "cohort_id": str(cohort_id) if cohort_id else None,
            "action": action,
            "window_start": window_start.isoformat() if window_start else None,
            "window_end": window_end.isoformat() if window_end else None,
        },
        "eligible_denominator": sum(x["eligible_denominator"] for x in results),
        "qualifying_count": sum(x["qualifying_count"] for x in results),
        "coverage_gaps": sum(x["coverage_gaps"] for x in results),
        "measured_count": sum(x["observation_count"] for x in results),
        "results": results,
        "scope_rechecked": True,
    }


# ---------------------------------------------------------------------------
# P1 C01 — Versioned configuration API
# ---------------------------------------------------------------------------

from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
)
from backend.app.services.configuration_service import (
    create_configuration,
    update_draft,
    test_configuration,
    publish_configuration,
    rollback_configuration,
)


class ConfigurationCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    kind: str
    content: dict
    credential_binding: str | None = None


class ConnectorCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    connector_key: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)


class ConfigurationDraftUpdate(BaseModel):
    expected_revision: int = Field(ge=1)
    content: dict
    credential_binding: str | None = None


class ConfigurationRevisionCommand(BaseModel):
    expected_revision: int = Field(ge=1)


class ConfigurationRollbackCommand(BaseModel):
    expected_revision: int = Field(ge=1)
    target_revision: int = Field(ge=1)


def _configuration_error(session, error):
    session.rollback()
    if isinstance(error, PermissionError):
        raise HTTPException(404, "Resource not found.")
    if isinstance(error, LookupError):
        raise HTTPException(404, "Resource not found.")
    if isinstance(error, ValueError):
        raise HTTPException(409, str(error))
    raise HTTPException(500, "Configuration operation failed.")


@router.get("/configurations")
def list_configurations(
    institution_id: UUID,
    program_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    access = _access(session, principal, institution_id)

    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles={"configuration_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(Configuration)
        .where(
            Configuration.institution_id == institution_id,
            Configuration.program_id == program_id,
        )
        .order_by(Configuration.created_at.desc())
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(row.id),
                "kind": row.kind,
                "current_revision": row.current_revision,
                "published_revision": row.published_revision,
                "created_at": row.created_at.isoformat(),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.post("/configurations", status_code=201)
def create_configuration_api(
    payload: ConfigurationCreate,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        access = _access(session, principal, payload.institution_id)
        config, revision = create_configuration(
            session,
            access=access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            kind=payload.kind,
            content=payload.content,
            credential_binding=payload.credential_binding,
        )
        session.commit()
        return {
            "id": str(config.id),
            "revision": revision.revision,
            "status": revision.status,
            "content_hash": revision.content_hash,
        }
    except (PermissionError, LookupError, ValueError) as error:
        _configuration_error(session, error)


@router.get("/connectors")
def list_connectors_api(
    institution_id: UUID,
    program_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    access = _access(session, principal, institution_id)
    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles={"technical_operator", "configuration_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    connectors = session.execute(
        select(Connector)
        .where(
            Connector.institution_id == institution_id,
            Connector.program_id == program_id,
        )
        .order_by(Connector.name, Connector.id)
    ).scalars().all()

    items = [
        {
            "id": str(item.id),
            "institution_id": str(item.institution_id),
            "program_id": str(item.program_id),
            "connector_key": item.connector_key,
            "name": item.name,
            "status": item.status,
            "revision": item.revision,
        }
        for item in connectors
    ]
    return {"items": items, "count": len(items)}


@router.post("/connectors", status_code=201)
def create_connector_api(
    payload: ConnectorCreate,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    access = _access(session, principal, payload.institution_id)

    if not scope_allows(
        access,
        institution_id=payload.institution_id,
        program_id=payload.program_id,
        required_roles={"configuration_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    program = session.execute(
        select(Program).where(
            Program.id == payload.program_id,
            Program.institution_id == payload.institution_id,
        )
    ).scalar_one_or_none()

    if program is None:
        raise HTTPException(404, "Resource not found.")

    connector_key = payload.connector_key.strip()
    name = payload.name.strip()

    if not connector_key or not name:
        raise HTTPException(422, "Connector key and name are required.")

    existing = session.execute(
        select(Connector).where(
            Connector.institution_id == payload.institution_id,
            Connector.connector_key == connector_key,
        )
    ).scalar_one_or_none()

    if existing is not None:
        raise HTTPException(409, "Connector key already exists.")

    connector = Connector(
        institution_id=payload.institution_id,
        program_id=payload.program_id,
        connector_key=connector_key,
        name=name,
        status="active",
        revision=1,
    )
    session.add(connector)
    session.commit()
    session.refresh(connector)

    return {
        "id": str(connector.id),
        "institution_id": str(connector.institution_id),
        "program_id": str(connector.program_id),
        "connector_key": connector.connector_key,
        "name": connector.name,
        "status": connector.status,
        "revision": connector.revision,
    }


@router.patch("/configurations/{configuration_id}/draft")
def update_configuration_draft_api(
    configuration_id: UUID,
    payload: ConfigurationDraftUpdate,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        config = session.get(Configuration, configuration_id)
        if config is None:
            raise HTTPException(404, "Resource not found.")

        access = _access(session, principal, config.institution_id)
        config, revision = update_draft(
            session,
            access=access,
            actor_id=principal.user_id,
            configuration_id=configuration_id,
            expected_revision=payload.expected_revision,
            content=payload.content,
            credential_binding=payload.credential_binding,
        )
        session.commit()
        return {
            "id": str(config.id),
            "revision": revision.revision,
            "status": revision.status,
            "content_hash": revision.content_hash,
        }
    except HTTPException:
        session.rollback()
        raise
    except (PermissionError, LookupError, ValueError) as error:
        _configuration_error(session, error)


@router.post("/configurations/{configuration_id}/test")
def test_configuration_api(
    configuration_id: UUID,
    payload: ConfigurationRevisionCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        config = session.get(Configuration, configuration_id)
        if config is None:
            raise HTTPException(404, "Resource not found.")

        access = _access(session, principal, config.institution_id)
        revision = test_configuration(
            session,
            access=access,
            actor_id=principal.user_id,
            configuration_id=configuration_id,
            expected_revision=payload.expected_revision,
        )
        session.commit()
        return {
            "id": str(config.id),
            "revision": revision.revision,
            "status": revision.status,
            "test_result": revision.test_result,
        }
    except HTTPException:
        session.rollback()
        raise
    except (PermissionError, LookupError, ValueError) as error:
        _configuration_error(session, error)


@router.post("/configurations/{configuration_id}/publish")
def publish_configuration_api(
    configuration_id: UUID,
    payload: ConfigurationRevisionCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        config = session.get(Configuration, configuration_id)
        if config is None:
            raise HTTPException(404, "Resource not found.")

        access = _access(session, principal, config.institution_id)
        config, revision = publish_configuration(
            session,
            access=access,
            actor_id=principal.user_id,
            configuration_id=configuration_id,
            expected_revision=payload.expected_revision,
        )
        session.commit()
        return {
            "id": str(config.id),
            "published_revision": config.published_revision,
            "status": revision.status,
        }
    except HTTPException:
        session.rollback()
        raise
    except (PermissionError, LookupError, ValueError) as error:
        _configuration_error(session, error)


@router.post("/configurations/{configuration_id}/rollback")
def rollback_configuration_api(
    configuration_id: UUID,
    payload: ConfigurationRollbackCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        config = session.get(Configuration, configuration_id)
        if config is None:
            raise HTTPException(404, "Resource not found.")

        access = _access(session, principal, config.institution_id)
        config, revision = rollback_configuration(
            session,
            access=access,
            actor_id=principal.user_id,
            configuration_id=configuration_id,
            target_revision=payload.target_revision,
            expected_revision=payload.expected_revision,
        )
        session.commit()
        return {
            "id": str(config.id),
            "revision": revision.revision,
            "status": revision.status,
            "source_revision": payload.target_revision,
        }
    except HTTPException:
        session.rollback()
        raise
    except (PermissionError, LookupError, ValueError) as error:
        _configuration_error(session, error)


# ---------------------------------------------------------------------------
# P1 C02 — Quotas, source refresh requests and identity reconciliation
# ---------------------------------------------------------------------------

from backend.app.models.c02_controls import (
    WorkloadQuotaPolicy,
    ConnectorRefreshRun,
    IdentityReconciliationProposal,
)
from backend.app.services.c02_control_service import (
    create_quota_policy,
    queue_connector_refresh,
    create_identity_reconciliation_proposal,
    decide_identity_reconciliation,
)


class QuotaPolicyCommand(BaseModel):
    institution_id: UUID
    workload_key: str = Field(min_length=1, max_length=100)
    max_units: int = Field(ge=1, le=10_000_000)
    window_seconds: int = Field(ge=1, le=31_536_000)


class ConnectorRefreshCommand(BaseModel):
    institution_id: UUID
    connector_id: UUID


class IdentityProposalCommand(BaseModel):
    institution_id: UUID
    source_identity_id: UUID
    candidate_identity_id: UUID
    reason_code: str = Field(min_length=1, max_length=100)
    evidence: dict = Field(default_factory=dict)


class IdentityDecisionCommand(BaseModel):
    institution_id: UUID
    decision: str
    decision_reason: str = Field(min_length=1, max_length=1000)


def _c02_error(session, error):
    session.rollback()
    if isinstance(error, PermissionError):
        raise HTTPException(404, "Resource not found.")
    if isinstance(error, LookupError):
        raise HTTPException(404, "Resource not found.")
    if isinstance(error, ValueError):
        raise HTTPException(409, str(error))
    raise HTTPException(500, "C02 operation failed.")


@router.get("/quotas")
def list_quota_policies(
    institution_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    access = _access(session, principal, institution_id)
    if not scope_allows(
        access,
        institution_id=institution_id,
        required_roles={"configuration_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(WorkloadQuotaPolicy)
        .where(WorkloadQuotaPolicy.institution_id == institution_id)
        .order_by(WorkloadQuotaPolicy.workload_key)
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(row.id),
                "workload_key": row.workload_key,
                "max_units": row.max_units,
                "window_seconds": row.window_seconds,
                "enabled": row.enabled,
                "revision": row.revision,
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.post("/quotas", status_code=201)
def save_quota_policy_api(
    payload: QuotaPolicyCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        access = _access(session, principal, payload.institution_id)
        row = create_quota_policy(
            session,
            access=access,
            institution_id=payload.institution_id,
            workload_key=payload.workload_key,
            max_units=payload.max_units,
            window_seconds=payload.window_seconds,
        )
        session.commit()
        return {
            "id": str(row.id),
            "workload_key": row.workload_key,
            "max_units": row.max_units,
            "window_seconds": row.window_seconds,
            "enabled": row.enabled,
            "revision": row.revision,
        }
    except (PermissionError, LookupError, ValueError) as error:
        _c02_error(session, error)


@router.post("/connector-refresh", status_code=202)
def request_connector_refresh_api(
    payload: ConnectorRefreshCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        access = _access(session, principal, payload.institution_id)
        run = queue_connector_refresh(
            session,
            access=access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            connector_id=payload.connector_id,
        )
        session.commit()
        return {
            "id": str(run.id),
            "status": run.status,
            "message": "Refresh request queued; no connector execution is claimed.",
        }
    except (PermissionError, LookupError, ValueError) as error:
        _c02_error(session, error)


@router.get("/connector-refresh")
def list_connector_refresh_runs(
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    access = _access(session, principal, institution_id)
    cohort = session.execute(
        select(Cohort.id).where(
            Cohort.id == cohort_id,
            Cohort.program_id == program_id,
            Cohort.institution_id == institution_id,
        )
    ).scalar_one_or_none()

    if cohort is None or not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        required_roles={"technical_operator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(ConnectorRefreshRun)
        .join(Connector, Connector.id == ConnectorRefreshRun.connector_id)
        .where(
            ConnectorRefreshRun.institution_id == institution_id,
            Connector.program_id == program_id,
        )
        .order_by(ConnectorRefreshRun.created_at.desc())
        .limit(100)
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(row.id),
                "connector_id": str(row.connector_id),
                "status": row.status,
                "created_at": row.created_at.isoformat(),
                "started_at": row.started_at.isoformat() if row.started_at else None,
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                "failure_code": row.failure_code,
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.post("/identity-reconciliation", status_code=201)
def create_identity_proposal_api(
    payload: IdentityProposalCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        access = _access(session, principal, payload.institution_id)
        proposal = create_identity_reconciliation_proposal(
            session,
            access=access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            source_identity_id=payload.source_identity_id,
            candidate_identity_id=payload.candidate_identity_id,
            reason_code=payload.reason_code,
            evidence=payload.evidence,
        )
        session.commit()
        return {
            "id": str(proposal.id),
            "status": proposal.status,
            "reason_code": proposal.reason_code,
            "created_at": proposal.created_at.isoformat(),
        }
    except (PermissionError, LookupError, ValueError) as error:
        _c02_error(session, error)


@router.get("/identity-reconciliation")
def list_identity_proposals_api(
    institution_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    access = _access(session, principal, institution_id)
    if not scope_allows(
        access,
        institution_id=institution_id,
        required_roles={"access_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(IdentityReconciliationProposal)
        .where(
            IdentityReconciliationProposal.institution_id == institution_id
        )
        .order_by(IdentityReconciliationProposal.created_at.desc())
        .limit(100)
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(row.id),
                "source_identity_id": str(row.source_identity_id),
                "candidate_identity_id": str(row.candidate_identity_id),
                "reason_code": row.reason_code,
                "evidence": row.evidence,
                "status": row.status,
                "created_at": row.created_at.isoformat(),
                "decided_at": row.decided_at.isoformat() if row.decided_at else None,
                "decision_reason": row.decision_reason,
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.post("/identity-reconciliation/{proposal_id}/decision")
def decide_identity_proposal_api(
    proposal_id: UUID,
    payload: IdentityDecisionCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        access = _access(session, principal, payload.institution_id)
        proposal = decide_identity_reconciliation(
            session,
            access=access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            proposal_id=proposal_id,
            decision=payload.decision,
            decision_reason=payload.decision_reason,
        )
        session.commit()
        return {
            "id": str(proposal.id),
            "status": proposal.status,
            "decided_by": str(proposal.decided_by),
            "decided_at": proposal.decided_at.isoformat(),
            "decision_reason": proposal.decision_reason,
            "identity_links_changed": False,
            "access_grants_changed": False,
        }
    except (PermissionError, LookupError, ValueError) as error:
        _c02_error(session, error)



@router.post("/access-grants/preview")
def preview_access_grant_api(
    payload: AccessGrantPreviewCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Preview the target's grants after a proposed delegated grant."""

    try:
        # Authentication may have opened an implicit read transaction.
        # Close it before the grant service starts its own transaction.
        session.rollback()
        return preview_access_grant(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            user_id=payload.user_id,
            role=payload.role,
            program_id=payload.program_id,
            cohort_id=payload.cohort_id,
            team_id=payload.team_id,
            reason=payload.reason,
        )
    except AccessDenied:
        raise HTTPException(404, "Resource not found.")
    except AccessValidationError as error:
        raise HTTPException(422, str(error))


@router.post("/access-grants", status_code=201)
def create_access_grant_api(
    payload: AccessGrantPreviewCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Create a delegated access grant with authorization and audit logging."""
    try:
        # Authentication may have opened an implicit read transaction.
        # Close it before the grant service starts its own transaction.
        session.rollback()
        grant_id = create_access_grant(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            user_id=payload.user_id,
            role=payload.role,
            program_id=payload.program_id,
            cohort_id=payload.cohort_id,
            team_id=payload.team_id,
            reason=payload.reason,
        )
        return {"id": str(grant_id), "status": "active"}
    except AccessDenied:
        raise HTTPException(404, "Resource not found.")
    except AccessValidationError as error:
        raise HTTPException(422, str(error))


@router.get("/connector-monitoring/health")
def list_connector_feed_health_api(
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """List connector freshness metadata within the selected academic scope."""
    access = _access(session, principal, institution_id)
    cohort = session.execute(select(Cohort.id).where(
        Cohort.id == cohort_id,
        Cohort.program_id == program_id,
        Cohort.institution_id == institution_id,
    )).scalar_one_or_none()
    if cohort is None or not scope_allows(
        access, institution_id=institution_id, program_id=program_id,
        cohort_id=None, required_roles={"technical_operator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(ConnectorFeedHealth)
        .join(Connector, Connector.id == ConnectorFeedHealth.connector_id)
        .where(
            ConnectorFeedHealth.institution_id == institution_id,
            Connector.program_id == program_id,
        )
        .order_by(ConnectorFeedHealth.updated_at.desc()).limit(100)
    ).scalars().all()

    now = datetime.now(timezone.utc)

    def effective_feed_status(row):
        if row.status == "failed":
            return "failed"
        if row.last_success_at is None:
            return "never_synced"
        last_success = row.last_success_at
        if last_success.tzinfo is None:
            last_success = last_success.replace(tzinfo=timezone.utc)
        return "stale" if (
            now - last_success
        ).total_seconds() > row.freshness_limit_seconds else "fresh"

    return {
        "items": [
            {
                "connector_id": str(row.connector_id),
                "status": effective_feed_status(row),
                "freshness_limit_seconds": row.freshness_limit_seconds,
                "last_attempt_at": row.last_attempt_at.isoformat() if row.last_attempt_at else None,
                "last_success_at": row.last_success_at.isoformat() if row.last_success_at else None,
                "last_failure_code": row.last_failure_code,
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ],
        "count": len(rows),
    }



@router.get("/connector-monitoring/checkpoints")
def list_connector_checkpoints_api(
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """List checkpoint metadata within the selected academic scope."""
    access = _access(session, principal, institution_id)

    cohort = session.execute(
        select(Cohort.id).where(
            Cohort.id == cohort_id,
            Cohort.program_id == program_id,
            Cohort.institution_id == institution_id,
        )
    ).scalar_one_or_none()

    if cohort is None or not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=None,
        required_roles={"technical_operator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(ConnectorCheckpoint)
        .join(
            Connector,
            Connector.id == ConnectorCheckpoint.connector_id,
        )
        .where(
            ConnectorCheckpoint.institution_id == institution_id,
            Connector.program_id == program_id,
        )
        .order_by(ConnectorCheckpoint.updated_at.desc())
        .limit(100)
    ).scalars().all()

    return {
        "items": [
            {
                "connector_id": str(row.connector_id),
                "has_source_watermark": bool(row.source_watermark),
                "last_successful_run_id": (
                    str(row.last_successful_run_id)
                    if row.last_successful_run_id else None
                ),
                "configuration_id": (
                    str(row.configuration_id)
                    if row.configuration_id else None
                ),
                "configuration_revision": row.configuration_revision,
                "program_id": (
                    str(row.program_id) if row.program_id else None
                ),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.get("/connector-monitoring/policy-runs")
def list_support_policy_runs_api(
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """List policy evaluation results within the selected academic scope."""
    access = _access(session, principal, institution_id)
    cohort = session.execute(select(Cohort.id).where(
        Cohort.id == cohort_id,
        Cohort.program_id == program_id,
        Cohort.institution_id == institution_id,
    )).scalar_one_or_none()
    if cohort is None or not scope_allows(
        access, institution_id=institution_id, program_id=program_id,
        cohort_id=None, required_roles={"technical_operator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(SupportPolicyRun).where(
            SupportPolicyRun.institution_id == institution_id,
            SupportPolicyRun.program_id == program_id,
        ).order_by(SupportPolicyRun.started_at.desc()).limit(100)
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(row.id),
                "program_id": str(row.program_id),
                "refresh_run_id": str(row.refresh_run_id),
                "configuration_id": str(row.configuration_id),
                "configuration_revision": row.configuration_revision,
                "status": row.status,
                "evaluated_count": row.evaluated_count,
                "affected_count": row.affected_count,
                "result_summary": {
                    key: value for key, value in (row.result_summary or {}).items()
                    if key not in {"source_event_revision_ids", "policy_content_hash"}
                },
                "started_at": row.started_at.isoformat(),
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            }
            for row in rows
        ],
        "count": len(rows),
    }


@router.get("/connector-monitoring/quarantine")
def list_connector_quarantine_api(
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """List safe quarantine metadata; never return source payloads or event IDs."""
    access = _access(session, principal, institution_id)
    cohort = session.execute(select(Cohort.id).where(
        Cohort.id == cohort_id,
        Cohort.program_id == program_id,
        Cohort.institution_id == institution_id,
    )).scalar_one_or_none()
    if cohort is None or not scope_allows(
        access, institution_id=institution_id, program_id=program_id,
        cohort_id=None, required_roles={"technical_operator"},
    ):
        raise HTTPException(404, "Resource not found.")

    rows = session.execute(
        select(ConnectorQuarantineRecord)
        .join(Connector, Connector.id == ConnectorQuarantineRecord.connector_id)
        .where(
            ConnectorQuarantineRecord.institution_id == institution_id,
            Connector.program_id == program_id,
        )
        .order_by(ConnectorQuarantineRecord.created_at.desc()).limit(100)
    ).scalars().all()

    return {
        "items": [
            {
                "id": str(row.id),
                "connector_id": str(row.connector_id),
                "refresh_run_id": str(row.refresh_run_id),
                "source_revision": row.source_revision,
                "reason_code": row.reason_code,
                "payload_digest": row.payload_digest,
                "status": row.status,
                "replayed_at": row.replayed_at.isoformat() if row.replayed_at else None,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
        "count": len(rows),
    }

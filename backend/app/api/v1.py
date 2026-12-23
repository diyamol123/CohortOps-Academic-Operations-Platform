"""Authenticated, institution-scoped case API."""

import base64
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.session import get_db
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    LearnerConsent,
)
from backend.app.models.proposals import Proposal, ProposalApproval, ProposalApprovalTarget
from backend.app.models.findings import FindingRevision, FindingMembership
from backend.app.models.access import AccessGrant, UserIdentity

from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorFeedHealth,
    ConnectorQuarantineRecord,
    SupportPolicyRun,
)
from backend.app.models.p5_outcomes import IdpGroupMapping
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
from backend.app.security.oidc import (
    AuthenticatedPrincipal,
    get_current_user,
    get_verified_idp_groups,
)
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
    AccessGrantNotFound,
    AccessRevisionConflict,
    AccessValidationError,
    preview_access_grant,
    create_access_grant,
)
from backend.app.services.p5_idp_mapping_service import (
    IdpMappingNotFound,
    IdpMappingRevisionConflict,
    create_idp_group_mapping_draft,
    list_idp_group_mappings,
    preview_idp_group_mapping,
    publish_idp_group_mapping,
    revoke_idp_group_mapping,
)
from backend.app.services.p5_outcome_service import (
    OUTCOME_PERMITTED_ROLES,
    OutcomeConflict,
    OutcomeNotFound,
    OutcomeValidationError,
    close_outcome_window,
    compute_outcome_intelligence,
    create_outcome_window,
    export_scoped_outcomes_csv,
    get_outcome_drilldown,
    get_outcome_lifecycle_trail,
    list_outcome_windows,
    trigger_outcome_review,
)
from backend.app.services.p5_readiness_service import (
    ReadinessPolicyBlock,
    ReadinessValidationError,
    get_readiness_overview,
    record_readiness_measurement,
    require_readiness_access,
    run_retention_evaluation,
    set_rollout_disposition,
    upsert_retention_policy,
)

from backend.app.services.proposal_approval_service import (
    ProposalApprovalError,
    approve_proposal,
)

from backend.app.services.case_brief_service import (
    CaseBriefConflict,
    CaseBriefNotFound,
    prepare_case_brief,
)

from backend.app.services.agent_run_service import (
    AgentRunError,
    AgentRunRevisionConflict,
    AgentRunSubjectNotFound,
    AgentRunTriggerConflict,
    enqueue_agent_run,
)
from backend.app.services.p4_planning_service import (
    command_summary_json,
    create_capacity_action_proposal,
    create_intervention_plan_proposal,
    get_team_capacity_summary,
    proposal_json,
    upsert_learner_consent,
)
from backend.app.workers.p4_dispatch_worker import (
    dispatch_p4_command_targets,
    reconcile_command_target,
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


class AgentRunCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    capability: str = Field(min_length=1, max_length=40)
    subject_id: UUID
    expected_revision: int = Field(ge=1)
    trigger_reference: UUID
    configuration_id: UUID | None = None


def _access(
    session,
    principal,
    institution_id,
    idp_groups: tuple[str, ...] | None = None,
):
    access = resolve_effective_access(
        session,
        user_id=principal.user_id,
        institution_id=institution_id,
        idp_groups=idp_groups,
    )
    if not access.grants:
        raise HTTPException(404, "Resource not found.")
    return access



@router.get("/context")
def get_workspace_context(
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    """Return academic choices permitted by the user's active access grants or IdP groups."""

    grants = session.execute(
        select(AccessGrant).where(
            AccessGrant.user_id == principal.user_id,
            AccessGrant.status == "active",
        )
    ).scalars().all()

    institution_ids = {grant.institution_id for grant in grants}
    if idp_groups:
        mapped_institutions = session.execute(
            select(IdpGroupMapping.institution_id).where(
                IdpGroupMapping.issuer == principal.issuer,
                IdpGroupMapping.group_name.in_(idp_groups),
                IdpGroupMapping.status == "published",
            )
        ).scalars().all()
        institution_ids.update(mapped_institutions)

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
            idp_groups=idp_groups,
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


def _agent_run_json(run, result, *, include_traces: bool):
    payload = {
        "id": str(run.id),
        "institution_id": str(run.institution_id),
        "program_id": str(run.program_id),
        "capability": run.capability,
        "cohort_id": str(run.cohort_id) if run.cohort_id else None,
        "case_id": str(run.case_id) if run.case_id else None,
        "trigger_revision": run.trigger_revision,
        "status": run.status,
        "queued_at": run.queued_at.isoformat(),
        "provider_executed": bool(run.status == "validated" and result is not None),
        "explanation": result.explanation if result is not None else None,
        "trace_visible": include_traces,
        "scope_rechecked": True,
    }
    if include_traces:
        payload.update({
            "trigger_reference": run.trigger_reference,
            "configuration_id": (
                str(run.configuration_id) if run.configuration_id else None
            ),
            "configuration_revision": run.configuration_revision,
            "failure_code": run.failure_code,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "provider": result.provider if result is not None else None,
            "deployment": result.deployment if result is not None else None,
        })
    return payload


def _agent_run_visible(session, access, run) -> tuple[bool, bool]:
    """Return (is_visible, include_restricted_traces) for an AgentRun."""
    from backend.app.models.signals import Signal

    include_traces = scope_allows(
        access,
        institution_id=run.institution_id,
        program_id=run.program_id,
        required_roles={"technical_operator", "configuration_administrator"},
    )
    if include_traces:
        return True, True

    if run.capability == "cohort_investigation" and run.cohort_id is not None:
        visible_signal = session.execute(
            _visible_signal_statement(access).where(
                Signal.institution_id == run.institution_id,
                Signal.program_id == run.program_id,
                Signal.cohort_id == run.cohort_id,
                Signal.enrollment_id.is_(None),
            ).limit(1)
        ).scalar_one_or_none()
        return visible_signal is not None, False

    if run.capability == "learner_case_preparation" and run.case_id is not None:
        visible_case = session.execute(
            apply_case_visibility_filter(
                select(SupportCase.id).where(
                    SupportCase.id == run.case_id,
                    SupportCase.institution_id == run.institution_id,
                    SupportCase.program_id == run.program_id,
                ),
                access,
            ).limit(1)
        ).scalar_one_or_none()
        return visible_case is not None, False

    if run.capability == "outcome_review":
        allowed = scope_allows(
            access,
            institution_id=run.institution_id,
            program_id=run.program_id,
            cohort_id=run.cohort_id,
            required_roles=OUTCOME_PERMITTED_ROLES,
        )
        return allowed, False

    return False, False


@router.get("/agent-runs", tags=["P3 Agent Runs"])
def list_agent_runs(
    institution_id: UUID,
    program_id: UUID | None = None,
    capability: str | None = None,
    cohort_id: UUID | None = None,
    case_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
    session: Session = Depends(get_db),
):
    """List P3 agent runs visible under current authorization; redact traces unless operator."""
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    stmt = select(AgentRun).where(AgentRun.institution_id == institution_id)
    if program_id is not None:
        stmt = stmt.where(AgentRun.program_id == program_id)
    if capability is not None:
        stmt = stmt.where(AgentRun.capability == capability)
    if cohort_id is not None:
        stmt = stmt.where(AgentRun.cohort_id == cohort_id)
    if case_id is not None:
        stmt = stmt.where(AgentRun.case_id == case_id)

    candidates = session.scalars(
        stmt.order_by(AgentRun.queued_at.desc(), AgentRun.id.desc()).limit(limit * 3)
    ).all()

    visible_rows = []
    for run in candidates:
        visible, include_traces = _agent_run_visible(session, access, run)
        if not visible:
            continue
        visible_rows.append((run, include_traces))
        if len(visible_rows) >= limit:
            break

    run_ids = [run.id for run, _ in visible_rows]
    results_by_run = {}
    if run_ids:
        for res in session.scalars(
            select(AgentRunResult).where(
                AgentRunResult.institution_id == institution_id,
                AgentRunResult.agent_run_id.in_(run_ids),
            )
        ).all():
            results_by_run[res.agent_run_id] = res

    items = [
        _agent_run_json(
            run,
            results_by_run.get(run.id),
            include_traces=include_traces,
        )
        for run, include_traces in visible_rows
    ]
    return {
        "items": items,
        "count": len(items),
        "scope_rechecked": True,
    }


@router.get("/agent-runs/{agent_run_id}", tags=["P3 Agent Runs"])
def get_agent_run(
    agent_run_id: UUID,
    institution_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Retrieve one P3 agent run and optional restricted operator trace."""
    access = _access(session, principal, institution_id)
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == agent_run_id,
            AgentRun.institution_id == institution_id,
        )
    )
    if run is None:
        raise HTTPException(404, "Resource not found.")

    visible, include_traces = _agent_run_visible(session, access, run)
    if not visible:
        raise HTTPException(404, "Resource not found.")

    result = session.scalar(
        select(AgentRunResult).where(
            AgentRunResult.institution_id == institution_id,
            AgentRunResult.agent_run_id == run.id,
        )
    )
    return _agent_run_json(run, result, include_traces=include_traces)


@router.get("/cases/{case_id}", tags=["P1 Case Operations"])
def get_case_detail(
    case_id: UUID,
    institution_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Return a visible case with history, follow-ups, agent runs, and CaseBriefs."""
    access = _access(session, principal, institution_id)
    case = session.execute(
        apply_case_visibility_filter(
            select(SupportCase).where(
                SupportCase.id == case_id,
                SupportCase.institution_id == institution_id,
            ),
            access,
        )
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(404, "Resource not found.")

    events = session.scalars(
        select(CaseEvent)
        .where(
            CaseEvent.institution_id == institution_id,
            CaseEvent.program_id == case.program_id,
            CaseEvent.case_id == case.id,
            CaseEvent.revision <= case.revision,
        )
        .order_by(CaseEvent.revision.asc())
    ).all()

    follow_ups = session.scalars(
        select(FollowUp)
        .where(
            FollowUp.institution_id == institution_id,
            FollowUp.program_id == case.program_id,
            FollowUp.case_id == case.id,
        )
        .order_by(FollowUp.created_at.desc(), FollowUp.id.desc())
    ).all()

    runs = session.scalars(
        select(AgentRun)
        .where(
            AgentRun.institution_id == institution_id,
            AgentRun.program_id == case.program_id,
            AgentRun.case_id == case.id,
        )
        .order_by(AgentRun.queued_at.desc(), AgentRun.id.desc())
    ).all()
    run_ids = [item.id for item in runs]
    results_by_run = {}
    if run_ids:
        for res in session.scalars(
            select(AgentRunResult).where(
                AgentRunResult.institution_id == institution_id,
                AgentRunResult.agent_run_id.in_(run_ids),
            )
        ).all():
            results_by_run[res.agent_run_id] = res

    include_traces = scope_allows(
        access,
        institution_id=institution_id,
        program_id=case.program_id,
        required_roles={"technical_operator", "configuration_administrator"},
    )

    briefs = session.scalars(
        select(CaseBrief)
        .where(
            CaseBrief.institution_id == institution_id,
            CaseBrief.program_id == case.program_id,
            CaseBrief.case_id == case.id,
        )
        .order_by(CaseBrief.created_at.desc())
    ).all()

    interventions = session.scalars(
        select(Intervention)
        .where(
            Intervention.institution_id == institution_id,
            Intervention.program_id == case.program_id,
            or_(
                Intervention.case_id == case.id,
                Intervention.enrollment_id == case.enrollment_id,
            ),
        )
        .order_by(Intervention.created_at.desc(), Intervention.id.desc())
    ).all()

    consents = session.scalars(
        select(LearnerConsent)
        .where(
            LearnerConsent.institution_id == institution_id,
            LearnerConsent.program_id == case.program_id,
            LearnerConsent.enrollment_id == case.enrollment_id,
        )
        .order_by(LearnerConsent.channel.asc())
    ).all()

    case_command_ids = session.scalars(
        select(ActionCommandTarget.command_id)
        .where(
            ActionCommandTarget.institution_id == institution_id,
            ActionCommandTarget.program_id == case.program_id,
            or_(
                ActionCommandTarget.case_id == case.id,
                ActionCommandTarget.enrollment_id == case.enrollment_id,
            ),
        )
    ).all()
    case_commands = (
        session.scalars(
            select(ActionCommand)
            .where(
                ActionCommand.institution_id == institution_id,
                ActionCommand.id.in_(set(case_command_ids)),
            )
            .order_by(ActionCommand.created_at.desc())
        ).all()
        if case_command_ids else []
    )
    command_summaries = []
    for cmd in case_commands:
        summary = command_summary_json(session, cmd)
        summary["targets"] = [
            target for target in summary["targets"]
            if target["case_id"] == str(case.id)
            or target["enrollment_id"] == str(case.enrollment_id)
        ]
        command_summaries.append(summary)

    return {
        "case": _case_json(case),
        "events": [
            {
                "id": str(ev.id),
                "revision": ev.revision,
                "event_type": ev.event_type,
                "from_status": ev.from_status,
                "to_status": ev.to_status,
                "reason": ev.reason,
                "event_data": ev.event_data,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in events
        ],
        "follow_ups": [_follow_up_json(item) for item in follow_ups],
        "agent_runs": [
            _agent_run_json(
                item,
                results_by_run.get(item.id),
                include_traces=include_traces,
            )
            for item in runs
        ],
        "briefs": [_case_brief_response(brief) for brief in briefs],
        "consents": [
            {
                "id": str(item.id),
                "channel": item.channel,
                "consent_status": item.consent_status,
                "recipient_destination": item.recipient_destination,
                "revision": item.revision,
                "evidence": item.evidence,
                "updated_at": item.updated_at.isoformat(),
            }
            for item in consents
        ],
        "interventions": [
            {
                "id": str(item.id),
                "intervention_type": item.intervention_type,
                "consent_status": item.consent_status,
                "delivery_status": item.delivery_status,
                "provider_correlation_id": item.provider_correlation_id,
                "created_at": item.created_at.isoformat(),
                "updated_at": item.updated_at.isoformat(),
            }
            for item in interventions
        ],
        "action_commands": command_summaries,
        "scope_rechecked": True,
    }


@router.get("/cases/{case_id}/briefs", tags=["P3 Case Briefs"])
def list_case_briefs(
    case_id: UUID,
    institution_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """List immutable CaseBriefs for a currently visible case."""
    access = _access(session, principal, institution_id)
    case = session.execute(
        apply_case_visibility_filter(
            select(SupportCase).where(
                SupportCase.id == case_id,
                SupportCase.institution_id == institution_id,
            ),
            access,
        )
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(404, "Resource not found.")

    briefs = session.scalars(
        select(CaseBrief)
        .where(
            CaseBrief.institution_id == institution_id,
            CaseBrief.program_id == case.program_id,
            CaseBrief.case_id == case.id,
        )
        .order_by(CaseBrief.created_at.desc())
    ).all()

    return {
        "items": [_case_brief_response(brief) for brief in briefs],
        "count": len(briefs),
        "scope_rechecked": True,
    }


@router.get("/operations/findings", tags=["P3 Cohort Findings"])
def list_operations_findings(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Expose scoped cohort findings and investigation summaries for Operations."""
    from sqlalchemy import and_, func
    from backend.app.models.academic import Cohort
    from backend.app.models.signals import Signal

    access = _access(session, principal, institution_id)
    stmt = _visible_signal_statement(access)
    if program_id is not None:
        stmt = stmt.where(Signal.program_id == program_id)
    if cohort_id is not None:
        stmt = stmt.where(
            or_(
                Signal.cohort_id == cohort_id,
                Signal.enrollment_id.in_(
                    select(Enrollment.id).where(
                        Enrollment.institution_id == institution_id,
                        Enrollment.cohort_id == cohort_id,
                    )
                ),
            )
        )

    signals = session.scalars(
        stmt.order_by(Signal.measured_at.desc(), Signal.id.desc()).limit(limit)
    ).all()

    if not signals:
        return {"items": [], "count": 0, "scope_rechecked": True}

    cohort_ids = {s.cohort_id for s in signals if s.cohort_id is not None}
    cohorts = {
        c.id: c
        for c in session.scalars(
            select(Cohort).where(
                Cohort.institution_id == institution_id,
                Cohort.id.in_(cohort_ids),
            )
        ).all()
    } if cohort_ids else {}

    signal_ids = [s.id for s in signals]
    revisions = session.scalars(
        select(FindingRevision)
        .where(
            FindingRevision.institution_id == institution_id,
            FindingRevision.triggering_signal_id.in_(signal_ids),
        )
        .order_by(FindingRevision.revision.desc())
    ).all()
    rev_by_signal = {}
    for rev in revisions:
        rev_by_signal.setdefault(rev.triggering_signal_id, rev)

    visible_enrollments = _visible_enrollment_statement(access)
    runs_by_signal = {}
    run_rows = session.scalars(
        select(AgentRun)
        .where(
            AgentRun.institution_id == institution_id,
            AgentRun.capability == "cohort_investigation",
            AgentRun.trigger_reference.in_([str(sid) for sid in signal_ids]),
        )
        .order_by(AgentRun.queued_at.desc())
    ).all()
    for run in run_rows:
        runs_by_signal.setdefault(run.trigger_reference, run)

    run_ids = [r.id for r in runs_by_signal.values()]
    results_by_run = {}
    if run_ids:
        for res in session.scalars(
            select(AgentRunResult).where(
                AgentRunResult.institution_id == institution_id,
                AgentRunResult.agent_run_id.in_(run_ids),
            )
        ).all():
            results_by_run[res.agent_run_id] = res

    items = []
    for sig in signals:
        rev = rev_by_signal.get(sig.id)
        if sig.cohort_id is None and rev is None:
            continue
        cohort = cohorts.get(sig.cohort_id) if sig.cohort_id is not None else None
        total_members = 0
        visible_member_ids = []
        open_case_enrollments = 0
        if rev is not None:
            membership_filter = [
                FindingMembership.institution_id == institution_id,
                FindingMembership.program_id == rev.program_id,
                FindingMembership.finding_id == rev.finding_id,
                FindingMembership.finding_revision == rev.revision,
            ]
            total_members = session.scalar(
                select(func.count()).select_from(FindingMembership).where(*membership_filter)
            ) or 0
            visible_member_ids = session.scalars(
                select(FindingMembership.enrollment_id).where(
                    *membership_filter,
                    FindingMembership.enrollment_id.in_(visible_enrollments),
                )
            ).all()
            if visible_member_ids:
                visible_cases = apply_case_visibility_filter(
                    select(SupportCase.enrollment_id).where(
                        SupportCase.institution_id == institution_id,
                        SupportCase.program_id == rev.program_id,
                        SupportCase.enrollment_id.in_(visible_member_ids),
                        SupportCase.status != "resolved",
                    ),
                    access,
                ).subquery()
                open_case_enrollments = session.scalar(
                    select(func.count(func.distinct(visible_cases.c.enrollment_id)))
                ) or 0

        visible_count = len(visible_member_ids)
        run = runs_by_signal.get(str(sig.id))
        result = results_by_run.get(run.id) if run is not None else None
        is_operator = scope_allows(
            access,
            institution_id=institution_id,
            program_id=sig.program_id,
            required_roles={"technical_operator", "configuration_administrator"},
        )

        items.append({
            "signal_id": str(sig.id),
            "finding_id": str(rev.finding_id) if rev is not None else None,
            "revision": rev.revision if rev is not None else None,
            "program_id": str(sig.program_id),
            "cohort_id": str(sig.cohort_id),
            "cohort_name": cohort.name if cohort is not None else None,
            "concern": sig.concern,
            "measured_at": sig.measured_at.isoformat(),
            "coverage_status": sig.coverage_status,
            "policy_revision": sig.policy_revision,
            "source_watermark": sig.source_watermark,
            "evidence_links": rev.evidence_links if rev is not None else [],
            "visible_affected_count": visible_count,
            "visibility_reduced": visible_count < total_members,
            "open_case_count": open_case_enrollments,
            "without_case_count": max(0, visible_count - open_case_enrollments),
            "investigation": (
                _agent_run_json(run, result, include_traces=is_operator)
                if run is not None
                else None
            ),
        })

    return {
        "items": items,
        "count": len(items),
        "scope_rechecked": True,
    }


@router.post("/agent-runs", status_code=202, tags=["P3 Agent Runs"])
def create_agent_run(
    payload: AgentRunCreate,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Create a scope-authorized, idempotent P3 run record.

    This endpoint only enqueues a durable record. It does not execute a
    provider, consume workload quota, or return generated learner content.
    """
    from backend.app.models.signals import Signal

    access = _access(session, principal, payload.institution_id)

    if payload.capability == "cohort_investigation":
        visible_signal = session.execute(
            _visible_signal_statement(access).where(
                Signal.id == payload.trigger_reference,
                Signal.institution_id == payload.institution_id,
                Signal.program_id == payload.program_id,
                Signal.cohort_id == payload.subject_id,
                Signal.enrollment_id.is_(None),
            ).limit(1)
        ).scalar_one_or_none()

        if visible_signal is None:
            session.rollback()
            raise HTTPException(404, "Resource not found.")

    elif payload.capability == "learner_case_preparation":
        visible_case = session.execute(
            apply_case_visibility_filter(
                select(SupportCase).where(
                    SupportCase.id == payload.subject_id,
                    SupportCase.institution_id == payload.institution_id,
                    SupportCase.program_id == payload.program_id,
                ),
                access,
            ).limit(1)
        ).scalar_one_or_none()

        if visible_case is None:
            session.rollback()
            raise HTTPException(404, "Resource not found.")

    else:
        session.rollback()
        raise HTTPException(422, "Unsupported P3 agent capability.")

    try:
        run = enqueue_agent_run(
            session,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            capability=payload.capability,
            subject_id=payload.subject_id,
            expected_revision=payload.expected_revision,
            trigger_reference=str(payload.trigger_reference),
            configuration_id=payload.configuration_id,
        )
        session.commit()

    except AgentRunSubjectNotFound as exc:
        session.rollback()
        raise HTTPException(404, "Resource not found.") from exc

    except AgentRunRevisionConflict as exc:
        session.rollback()
        raise HTTPException(409, "Subject revision has changed.") from exc

    except AgentRunTriggerConflict as exc:
        session.rollback()
        raise HTTPException(409, "A run already exists for a different trigger.") from exc

    except AgentRunError as exc:
        session.rollback()
        raise HTTPException(409, "The agent run could not be enqueued.") from exc

    except ValueError as exc:
        session.rollback()
        raise HTTPException(422, "Invalid agent-run request.") from exc

    except Exception:
        session.rollback()
        raise

    return {
        "id": str(run.id),
        "institution_id": str(run.institution_id),
        "program_id": str(run.program_id),
        "capability": run.capability,
        "cohort_id": str(run.cohort_id) if run.cohort_id else None,
        "case_id": str(run.case_id) if run.case_id else None,
        "trigger_revision": run.trigger_revision,
        "configuration_id": (
            str(run.configuration_id) if run.configuration_id else None
        ),
        "configuration_revision": run.configuration_revision,
        "status": run.status,
        "failure_code": run.failure_code,
        "queued_at": run.queued_at.isoformat(),
        "provider_executed": False,
        "scope_rechecked": True,
    }


def _case_brief_response(brief):
    return {
        "id": str(brief.id),
        "institution_id": str(brief.institution_id),
        "program_id": str(brief.program_id),
        "case_id": str(brief.case_id),
        "agent_run_id": str(brief.agent_run_id),
        "case_revision": brief.case_revision,
        "generation_mode": brief.generation_mode,
        "brief_content": brief.brief_content,
        "evidence_refs": brief.evidence_refs,
        "created_at": brief.created_at.isoformat(),
        "provider_executed": bool(brief.brief_content.get("provider_executed")),
        "scope_rechecked": True,
    }


@router.post(
    "/agent-runs/{agent_run_id}/case-brief",
    status_code=201,
    tags=["P3 Case Briefs"],
)
def create_case_brief(
    agent_run_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Prepare or replay a deterministic brief for a visible learner case."""

    access = _access(session, principal, institution_id)

    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == agent_run_id,
            AgentRun.institution_id == institution_id,
            AgentRun.program_id == program_id,
        )
    )
    if run is None or run.case_id is None:
        session.rollback()
        raise HTTPException(404, "Resource not found.")

    visible_case = session.execute(
        apply_case_visibility_filter(
            select(SupportCase.id).where(
                SupportCase.id == run.case_id,
                SupportCase.institution_id == institution_id,
                SupportCase.program_id == program_id,
            ),
            access,
        ).limit(1)
    ).scalar_one_or_none()

    if visible_case is None:
        session.rollback()
        raise HTTPException(404, "Resource not found.")

    try:
        brief = prepare_case_brief(
            session,
            agent_run_id=agent_run_id,
            institution_id=institution_id,
            program_id=program_id,
        )
        session.commit()
        session.refresh(brief)
    except CaseBriefNotFound as exc:
        session.rollback()
        raise HTTPException(404, "Resource not found.") from exc
    except CaseBriefConflict as exc:
        session.rollback()
        raise HTTPException(409, "Case brief is not eligible for preparation.") from exc
    except Exception:
        session.rollback()
        raise

    return _case_brief_response(brief)


@router.get(
    "/case-briefs/{brief_id}",
    tags=["P3 Case Briefs"],
)
def get_case_brief(
    brief_id: UUID,
    institution_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Retrieve an immutable brief after rechecking current case visibility."""

    access = _access(session, principal, institution_id)

    brief = session.scalar(
        select(CaseBrief).where(
            CaseBrief.id == brief_id,
            CaseBrief.institution_id == institution_id,
        )
    )
    if brief is None:
        raise HTTPException(404, "Resource not found.")

    visible_case = session.execute(
        apply_case_visibility_filter(
            select(SupportCase.id).where(
                SupportCase.id == brief.case_id,
                SupportCase.institution_id == brief.institution_id,
                SupportCase.program_id == brief.program_id,
            ),
            access,
        ).limit(1)
    ).scalar_one_or_none()

    if visible_case is None:
        raise HTTPException(404, "Resource not found.")

    return _case_brief_response(brief)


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
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
    session: Session = Depends(get_db),
):
    """Return scoped outcome denominators, coverage gaps, funnel separation and cross-program summary."""
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    has_scope_role = any(
        g.role in OUTCOME_PERMITTED_ROLES
        and (program_id is None or g.program_id is None or g.program_id == program_id)
        and (cohort_id is None or g.cohort_id is None or g.cohort_id == cohort_id)
        for g in access.grants
    )
    if not has_scope_role:
        raise HTTPException(403, "Outcome reporting access is not available.")

    try:
        return compute_outcome_intelligence(
            session,
            access=access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
            action=action,
            window_start=window_start,
            window_end=window_end,
        )
    except OutcomeValidationError as exc:
        raise HTTPException(422, str(exc))


# ---------------------------------------------------------------------------
# P1 C01 — Versioned configuration API
# ---------------------------------------------------------------------------

from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
    ConfigurationEvent,
)
from backend.app.services.configuration_service import (
    create_configuration,
    update_draft,
    test_configuration,
    publish_configuration,
    rollback_configuration,
    approve_model_provider,
    revoke_model_provider,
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
    preserve_credential_binding: bool = False


class ConfigurationRevisionCommand(BaseModel):
    expected_revision: int = Field(ge=1)


class ProviderApprovalCommand(BaseModel):
    expected_revision: int = Field(ge=1)
    expires_at: datetime | None = None


class ProviderRevocationCommand(BaseModel):
    expected_revision: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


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
            preserve_credential_binding=payload.preserve_credential_binding,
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


@router.post("/configurations/{configuration_id}/provider-approval")
def approve_model_provider_api(
    configuration_id: UUID,
    payload: ProviderApprovalCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        config = session.get(Configuration, configuration_id)
        if config is None:
            raise HTTPException(404, "Resource not found.")

        access = _access(session, principal, config.institution_id)
        event = approve_model_provider(
            session,
            access=access,
            actor_id=principal.user_id,
            configuration_id=configuration_id,
            expected_revision=payload.expected_revision,
            expires_at=payload.expires_at,
        )
        session.commit()
        return {
            "approval_event_id": str(event.id),
            "configuration_id": str(event.configuration_id),
            "revision": event.configuration_revision,
            "action": event.action,
            "content_hash": event.content_hash,
            "decision_at": event.decision_at,
            "expires_at": event.expires_at,
        }
    except HTTPException:
        session.rollback()
        raise
    except (PermissionError, LookupError, ValueError) as error:
        _configuration_error(session, error)


@router.post("/configurations/{configuration_id}/provider-revocation")
def revoke_model_provider_api(
    configuration_id: UUID,
    payload: ProviderRevocationCommand,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    try:
        config = session.get(Configuration, configuration_id)
        if config is None:
            raise HTTPException(404, "Resource not found.")

        access = _access(session, principal, config.institution_id)
        event = revoke_model_provider(
            session,
            access=access,
            actor_id=principal.user_id,
            configuration_id=configuration_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
        )
        session.commit()
        return {
            "approval_event_id": str(event.id),
            "configuration_id": str(event.configuration_id),
            "revision": event.configuration_revision,
            "action": event.action,
            "decision_at": event.decision_at,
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



@router.get("/configurations/{configuration_id}/revisions")
def list_configuration_revisions(
    configuration_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    config = session.get(Configuration, configuration_id)
    if config is None:
        raise HTTPException(404, "Resource not found.")

    access = _access(session, principal, config.institution_id)
    if not scope_allows(
        access,
        institution_id=config.institution_id,
        program_id=config.program_id,
        required_roles={"configuration_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    revisions = session.scalars(
        select(ConfigurationRevision)
        .where(
            ConfigurationRevision.configuration_id == config.id,
            ConfigurationRevision.institution_id == config.institution_id,
            ConfigurationRevision.program_id == config.program_id,
        )
        .order_by(ConfigurationRevision.revision.desc())
    ).all()

    return {
        "items": [
            {
                "revision": row.revision,
                "status": row.status,
                "content": row.content,
                "content_hash": row.content_hash,
                "has_credential_binding": bool(row.credential_binding),
                "tested_at": row.tested_at.isoformat() if row.tested_at else None,
                "tested_by": str(row.tested_by) if row.tested_by else None,
                "test_result": row.test_result,
                "created_at": row.created_at.isoformat(),
                "created_by": str(row.created_by),
            }
            for row in revisions
        ],
        "count": len(revisions),
    }


@router.get("/configurations/{configuration_id}/events")
def list_configuration_events(
    configuration_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    from backend.app.models.provider_approval import ProviderApprovalEvent

    config = session.get(Configuration, configuration_id)
    if config is None:
        raise HTTPException(404, "Resource not found.")

    access = _access(session, principal, config.institution_id)
    if not scope_allows(
        access,
        institution_id=config.institution_id,
        program_id=config.program_id,
        required_roles={"configuration_administrator"},
    ):
        raise HTTPException(404, "Resource not found.")

    events = session.scalars(
        select(ConfigurationEvent)
        .where(
            ConfigurationEvent.configuration_id == config.id,
            ConfigurationEvent.institution_id == config.institution_id,
            ConfigurationEvent.program_id == config.program_id,
        )
    ).all()

    approval_events = session.scalars(
        select(ProviderApprovalEvent)
        .where(
            ProviderApprovalEvent.configuration_id == config.id,
            ProviderApprovalEvent.institution_id == config.institution_id,
            ProviderApprovalEvent.program_id == config.program_id,
        )
    ).all()

    combined = [
        (
            row.decision_at,
            str(row.id),
            {
                "revision": row.revision,
                "actor_id": str(row.actor_id),
                "action": row.action,
                "correlation_id": str(row.correlation_id),
                "decision_at": row.decision_at.isoformat(),
            },
        )
        for row in events
    ]
    combined.extend(
        (
            row.decision_at,
            str(row.id),
            {
                "revision": row.configuration_revision,
                "actor_id": str(row.actor_id),
                "action": f"provider_{row.action}",
                "correlation_id": str(row.correlation_id),
                "decision_at": row.decision_at.isoformat(),
            },
        )
        for row in approval_events
    )
    combined.sort(key=lambda item: (item[0], item[1]), reverse=True)

    return {
        "items": [item[2] for item in combined],
        "count": len(combined),
    }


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
        cohort_id=None,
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


# ---------------------------------------------------------------------------
# P4 — Coordinated Interventions, Capacity & Escalation, and Controlled Dispatch
# ---------------------------------------------------------------------------


class LearnerConsentUpsert(BaseModel):
    institution_id: UUID
    program_id: UUID
    channel: str = Field(min_length=1, max_length=32)
    consent_status: str = Field(min_length=1, max_length=32)
    recipient_destination: str | None = Field(default=None, max_length=255)
    evidence: dict = Field(default_factory=dict)


class InterventionPlanProposalCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    case_id: UUID
    playbook_key: str = Field(min_length=1, max_length=100)
    recipient_destination: str | None = Field(default=None, max_length=255)
    outreach_config_id: UUID | None = None
    expires_at: datetime | None = None


class CapacityProposalTargetItem(BaseModel):
    enrollment_id: UUID
    case_id: UUID | None = None
    target_team_id: str | None = Field(default=None, max_length=100)
    target_assignee_id: UUID | None = None
    follow_up_title: str | None = Field(default=None, max_length=200)
    follow_up_days: int | None = Field(default=None, ge=1, le=90)
    include_outreach: bool = False
    recipient_destination: str | None = Field(default=None, max_length=255)


class CapacityActionProposalCreate(BaseModel):
    institution_id: UUID
    program_id: UUID
    kind: str = Field(min_length=1, max_length=60)
    finding_id: UUID | None = None
    finding_revision: int | None = Field(default=None, ge=1)
    targets: list[CapacityProposalTargetItem] = Field(min_length=1, max_length=500)
    playbook_key: str | None = Field(default=None, max_length=100)
    outreach_config_id: UUID | None = None
    expires_at: datetime | None = None


class CommandDispatchRequest(BaseModel):
    institution_id: UUID
    limit: int = Field(default=50, ge=1, le=200)


class CommandTargetReconcileRequest(BaseModel):
    institution_id: UUID
    mode: str = Field(min_length=1, max_length=40)
    resolution: str | None = Field(default=None, max_length=40)
    note: str = Field(min_length=1, max_length=1000)


def _p4_error(session: Session, error: Exception):
    session.rollback()
    if isinstance(error, PermissionError):
        raise HTTPException(403, str(error))
    if isinstance(error, LookupError):
        raise HTTPException(404, str(error))
    if isinstance(error, ValueError):
        raise HTTPException(422, str(error))
    raise HTTPException(500, "P4 operation failed.")


def _filter_visible_command_summary(
    session: Session,
    *,
    access,
    command: ActionCommand,
    permitted_roles: set[str],
) -> dict | None:
    summary = command_summary_json(session, command)
    enrollment_ids = [UUID(t["enrollment_id"]) for t in summary["targets"]]
    case_ids = [UUID(t["case_id"]) for t in summary["targets"] if t["case_id"]]
    enrollments = {
        enr.id: enr
        for enr in session.scalars(
            select(Enrollment).where(
                Enrollment.institution_id == command.institution_id,
                Enrollment.program_id == command.program_id,
                Enrollment.id.in_(enrollment_ids),
            )
        ).all()
    } if enrollment_ids else {}
    cases = {
        case.id: case
        for case in session.scalars(
            select(SupportCase).where(
                SupportCase.institution_id == command.institution_id,
                SupportCase.program_id == command.program_id,
                SupportCase.id.in_(case_ids),
            )
        ).all()
    } if case_ids else {}

    visible_targets = []
    for target in summary["targets"]:
        enr = enrollments.get(UUID(target["enrollment_id"]))
        case = cases.get(UUID(target["case_id"])) if target["case_id"] else None
        team_id = case.team_id if case else target["target_team_id"]
        if scope_allows(
            access,
            institution_id=command.institution_id,
            program_id=command.program_id,
            cohort_id=enr.cohort_id if enr else None,
            team_id=team_id,
            required_roles=permitted_roles,
        ):
            visible_targets.append(target)

    if not visible_targets:
        return None

    filtered = dict(summary)
    filtered["targets"] = visible_targets
    filtered["status_counts"] = {}
    for target in visible_targets:
        st = target["execution_status"]
        filtered["status_counts"][st] = filtered["status_counts"].get(st, 0) + 1
    filtered["visibility_reduced"] = len(visible_targets) < len(summary["targets"])
    return filtered


def _consent_scope_allowed(
    session: Session,
    *,
    access,
    user_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    enrollment: Enrollment,
    required_roles: set[str],
) -> bool:
    if scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=enrollment.cohort_id,
        required_roles=required_roles,
    ):
        return True

    active_cases = session.scalars(
        select(SupportCase).where(
            SupportCase.institution_id == institution_id,
            SupportCase.program_id == program_id,
            SupportCase.enrollment_id == enrollment.id,
            SupportCase.status != "resolved",
        )
    ).all()
    for active_case in active_cases:
        if scope_allows(
            access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=enrollment.cohort_id,
            team_id=active_case.team_id,
            required_roles=required_roles,
        ):
            return True
        if active_case.assignee_id == str(user_id) and any(
            grant.role in required_roles
            and grant.program_id in (None, program_id)
            and grant.cohort_id in (None, enrollment.cohort_id)
            for grant in access.grants
        ):
            return True
    return False


@router.get("/learners/{enrollment_id}/consent")
def get_learner_consent_api(
    enrollment_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Return scoped outreach consent records for an enrollment."""
    access = _access(session, principal, institution_id)
    enrollment = session.scalar(
        select(Enrollment).where(
            Enrollment.id == enrollment_id,
            Enrollment.institution_id == institution_id,
            Enrollment.program_id == program_id,
        )
    )
    if enrollment is None:
        raise HTTPException(404, "Resource not found.")
    if not _consent_scope_allowed(
        session,
        access=access,
        user_id=principal.user_id,
        institution_id=institution_id,
        program_id=program_id,
        enrollment=enrollment,
        required_roles={"counselor", "academic_operations_manager", "program_owner"},
    ):
        raise HTTPException(403, "Consent access permission is not available.")

    consents = session.scalars(
        select(LearnerConsent).where(
            LearnerConsent.institution_id == institution_id,
            LearnerConsent.program_id == program_id,
            LearnerConsent.enrollment_id == enrollment_id,
        ).order_by(LearnerConsent.channel.asc())
    ).all()
    return {
        "enrollment_id": str(enrollment_id),
        "items": [
            {
                "id": str(item.id),
                "channel": item.channel,
                "consent_status": item.consent_status,
                "recipient_destination": item.recipient_destination,
                "revision": item.revision,
                "evidence": item.evidence,
                "updated_at": item.updated_at.isoformat(),
            }
            for item in consents
        ],
    }


@router.put("/learners/{enrollment_id}/consent")
def upsert_learner_consent_api(
    enrollment_id: UUID,
    payload: LearnerConsentUpsert,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Create or update learner outreach consent on a synthetic channel destination."""
    access = _access(session, principal, payload.institution_id)
    enrollment = session.scalar(
        select(Enrollment).where(
            Enrollment.id == enrollment_id,
            Enrollment.institution_id == payload.institution_id,
            Enrollment.program_id == payload.program_id,
        )
    )
    if enrollment is None:
        raise HTTPException(404, "Resource not found.")
    if not _consent_scope_allowed(
        session,
        access=access,
        user_id=principal.user_id,
        institution_id=payload.institution_id,
        program_id=payload.program_id,
        enrollment=enrollment,
        required_roles={"counselor", "academic_operations_manager"},
    ):
        raise HTTPException(403, "Consent update permission is not available.")

    try:
        consent = upsert_learner_consent(
            session,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            enrollment_id=enrollment_id,
            channel=payload.channel.strip(),
            consent_status=payload.consent_status.strip(),
            recipient_destination=payload.recipient_destination,
            evidence=payload.evidence,
            actor_id=principal.user_id,
        )
        session.commit()
        return {
            "id": str(consent.id),
            "enrollment_id": str(consent.enrollment_id),
            "channel": consent.channel,
            "consent_status": consent.consent_status,
            "recipient_destination": consent.recipient_destination,
            "revision": consent.revision,
            "evidence": consent.evidence,
            "updated_at": consent.updated_at.isoformat(),
        }
    except (PermissionError, LookupError, ValueError) as exc:
        _p4_error(session, exc)


@router.get("/team-capacity")
def get_team_capacity_api(
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Return scoped team capacity, overdue follow-ups, eligible owners, and reassignment candidates."""
    access = _access(session, principal, institution_id)
    program = session.scalar(
        select(Program.id).where(
            Program.id == program_id,
            Program.institution_id == institution_id,
        )
    )
    if program is None:
        raise HTTPException(404, "Resource not found.")
    if cohort_id is not None:
        cohort = session.scalar(
            select(Cohort.id).where(
                Cohort.id == cohort_id,
                Cohort.institution_id == institution_id,
                Cohort.program_id == program_id,
            )
        )
        if cohort is None:
            raise HTTPException(404, "Resource not found.")

    try:
        return get_team_capacity_summary(
            session,
            access=access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _p4_error(session, exc)


@router.get("/proposals")
def list_proposals_api(
    institution_id: UUID,
    program_id: UUID,
    kind: str | None = None,
    status: str | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """List scoped intervention and capacity proposals for review."""
    access = _access(session, principal, institution_id)
    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles={
            "academic_operations_manager",
            "program_owner",
            "counselor",
            "technical_operator",
            "auditor",
        },
    ):
        raise HTTPException(403, "Proposal access permission is not available.")

    stmt = (
        select(Proposal)
        .where(
            Proposal.institution_id == institution_id,
            Proposal.program_id == program_id,
        )
        .order_by(Proposal.created_at.desc(), Proposal.id.desc())
        .limit(100)
    )
    if kind:
        stmt = stmt.where(Proposal.kind == kind)
    if status:
        stmt = stmt.where(Proposal.status == status)

    rows = session.scalars(stmt).all()
    items = []
    for row in rows:
        if row.case_id is not None:
            case = session.scalar(
                apply_case_visibility_filter(
                    select(SupportCase).where(
                        SupportCase.id == row.case_id,
                        SupportCase.institution_id == institution_id,
                    ),
                    access,
                )
            )
            if case is None:
                continue
        elif row.finding_id is not None:
            finding_rev = session.scalar(
                select(FindingRevision).where(
                    FindingRevision.institution_id == institution_id,
                    FindingRevision.program_id == program_id,
                    FindingRevision.finding_id == row.finding_id,
                    FindingRevision.revision == row.finding_revision,
                )
            )
            if finding_rev is None or not scope_allows(
                access,
                institution_id=institution_id,
                program_id=program_id,
                cohort_id=finding_rev.cohort_id if finding_rev.scope_type == "cohort" else None,
                required_roles={
                    "academic_operations_manager",
                    "program_owner",
                    "auditor",
                },
            ):
                continue
        items.append(proposal_json(session, row))
    return {"items": items, "count": len(items)}


@router.get("/proposals/{proposal_id}")
def get_proposal_api(
    proposal_id: UUID,
    institution_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Return one scoped proposal and its bound action commands."""
    access = _access(session, principal, institution_id)
    proposal = session.scalar(
        select(Proposal).where(
            Proposal.id == proposal_id,
            Proposal.institution_id == institution_id,
        )
    )
    if proposal is None:
        raise HTTPException(404, "Resource not found.")
    if proposal.case_id is not None:
        case = session.scalar(
            apply_case_visibility_filter(
                select(SupportCase).where(
                    SupportCase.id == proposal.case_id,
                    SupportCase.institution_id == institution_id,
                ),
                access,
            )
        )
        if case is None:
            raise HTTPException(404, "Resource not found.")
    elif proposal.finding_id is not None:
        finding_rev = session.scalar(
            select(FindingRevision).where(
                FindingRevision.institution_id == institution_id,
                FindingRevision.program_id == proposal.program_id,
                FindingRevision.finding_id == proposal.finding_id,
                FindingRevision.revision == proposal.finding_revision,
            )
        )
        if finding_rev is None or not scope_allows(
            access,
            institution_id=institution_id,
            program_id=proposal.program_id,
            cohort_id=finding_rev.cohort_id if finding_rev.scope_type == "cohort" else None,
            required_roles={"academic_operations_manager", "program_owner", "auditor"},
        ):
            raise HTTPException(404, "Resource not found.")
    elif not scope_allows(
        access,
        institution_id=institution_id,
        program_id=proposal.program_id,
        required_roles={"academic_operations_manager", "program_owner"},
    ):
        raise HTTPException(404, "Resource not found.")
    return proposal_json(session, proposal)


@router.post("/proposals/intervention-plans", status_code=201)
def create_intervention_plan_proposal_api(
    payload: InterventionPlanProposalCreate,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Create a draft intervention plan proposal bound to case revision, playbook, and consent."""
    access = _access(session, principal, payload.institution_id)
    try:
        result = create_intervention_plan_proposal(
            session,
            access=access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            case_id=payload.case_id,
            playbook_key=payload.playbook_key.strip(),
            recipient_destination=payload.recipient_destination,
            outreach_config_id=payload.outreach_config_id,
            expires_at=payload.expires_at,
        )
        session.commit()
        return result
    except (PermissionError, LookupError, ValueError) as exc:
        _p4_error(session, exc)


@router.post("/proposals/capacity-actions", status_code=201)
def create_capacity_action_proposal_api(
    payload: CapacityActionProposalCreate,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Create a reviewable bulk assignment or escalation proposal without mutating cases."""
    access = _access(session, principal, payload.institution_id)
    try:
        result = create_capacity_action_proposal(
            session,
            access=access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            kind=payload.kind.strip(),
            finding_id=payload.finding_id,
            finding_revision=payload.finding_revision,
            targets=[item.model_dump() for item in payload.targets],
            playbook_key=payload.playbook_key.strip() if payload.playbook_key else None,
            outreach_config_id=payload.outreach_config_id,
            expires_at=payload.expires_at,
        )
        session.commit()
        return result
    except (PermissionError, LookupError, ValueError) as exc:
        _p4_error(session, exc)


@router.get("/commands")
def list_commands_api(
    institution_id: UUID,
    program_id: UUID,
    status: str | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """List scoped action commands with per-target statuses and immutable delivery attempts."""
    access = _access(session, principal, institution_id)
    permitted_roles = {
        "academic_operations_manager",
        "counselor",
        "program_owner",
        "technical_operator",
        "auditor",
    }
    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles=permitted_roles,
    ):
        raise HTTPException(403, "Command visibility permission is not available.")

    stmt = (
        select(ActionCommand)
        .where(
            ActionCommand.institution_id == institution_id,
            ActionCommand.program_id == program_id,
        )
        .order_by(ActionCommand.created_at.desc(), ActionCommand.id.desc())
        .limit(100)
    )
    if status:
        stmt = stmt.where(ActionCommand.status == status)

    commands = session.scalars(stmt).all()
    items = []
    for cmd in commands:
        filtered = _filter_visible_command_summary(
            session,
            access=access,
            command=cmd,
            permitted_roles=permitted_roles,
        )
        if filtered is not None:
            items.append(filtered)
    return {"items": items, "count": len(items)}


@router.get("/commands/{command_id}")
def get_command_api(
    command_id: UUID,
    institution_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Return one scoped action command and its per-target execution trace."""
    access = _access(session, principal, institution_id)
    command = session.scalar(
        select(ActionCommand).where(
            ActionCommand.id == command_id,
            ActionCommand.institution_id == institution_id,
        )
    )
    if command is None:
        raise HTTPException(404, "Resource not found.")
    filtered = _filter_visible_command_summary(
        session,
        access=access,
        command=command,
        permitted_roles={
            "academic_operations_manager",
            "counselor",
            "program_owner",
            "technical_operator",
            "auditor",
        },
    )
    if filtered is None:
        raise HTTPException(404, "Resource not found.")
    return filtered


@router.post("/commands/{command_id}/dispatch")
def dispatch_command_api(
    command_id: UUID,
    payload: CommandDispatchRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Run leased, idempotent dispatch for pending targets of one approved ActionCommand."""
    access = _access(session, principal, payload.institution_id)
    command = session.scalar(
        select(ActionCommand).where(
            ActionCommand.id == command_id,
            ActionCommand.institution_id == payload.institution_id,
        )
    )
    if command is None:
        raise HTTPException(404, "Resource not found.")

    visible = _filter_visible_command_summary(
        session,
        access=access,
        command=command,
        permitted_roles={"academic_operations_manager", "counselor", "technical_operator"},
    )
    if visible is None or visible.get("visibility_reduced"):
        raise HTTPException(403, "Command dispatch requires authority over all targets.")

    bind = session.get_bind()
    session.commit()
    session_factory = sessionmaker(
        bind=bind,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )
    dispatch_results = dispatch_p4_command_targets(
        session_factory=session_factory,
        command_id=command_id,
        limit=payload.limit,
        worker_id=f"api:{principal.user_id}",
    )
    session.expire_all()
    refreshed = session.scalar(
        select(ActionCommand).where(ActionCommand.id == command_id)
    )
    return {
        "results": dispatch_results,
        "command": command_summary_json(session, refreshed),
    }


@router.post("/commands/{command_id}/targets/{target_id}/reconcile")
def reconcile_command_target_api(
    command_id: UUID,
    target_id: UUID,
    payload: CommandTargetReconcileRequest,
    request: Request,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Reconcile an unknown_delivery target cleanly without unsafe automatic retry."""

    def precondition():
        _access(session, principal, payload.institution_id)

    def perform():
        fresh_access = _access(session, principal, payload.institution_id)
        result = reconcile_command_target(
            session,
            access=fresh_access,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            command_id=command_id,
            target_id=target_id,
            mode=payload.mode.strip(),
            resolution=payload.resolution.strip() if payload.resolution else None,
            note=payload.note.strip(),
            correlation_id=getattr(request.state, "request_id", uuid4()),
        )
        return 200, result

    session.rollback()
    try:
        status_code, body, replayed = execute_idempotent(
            session,
            institution_id=payload.institution_id,
            actor_id=str(principal.user_id),
            operation=f"command:{command_id}:target:{target_id}:reconcile",
            key=idempotency_key,
            request_payload={
                "command_id": str(command_id),
                "target_id": str(target_id),
                **payload.model_dump(mode="json"),
            },
            callback=perform,
            precondition=precondition,
        )
    except HTTPException:
        raise
    except (PermissionError, LookupError, ValueError, IdempotencyConflict) as exc:
        session.rollback()
        if isinstance(exc, IdempotencyConflict):
            raise HTTPException(409, str(exc))
        _p4_error(session, exc)

    response.status_code = status_code
    response.headers["Idempotency-Replayed"] = str(replayed).lower()
    return body


# ---------------------------------------------------------------------------
# P5 — AD-01 IdP Group Mappings, Outcome Intelligence, and Readiness
# ---------------------------------------------------------------------------


class IdpGroupMappingCreateRequest(BaseModel):
    institution_id: UUID
    issuer: str = Field(min_length=1, max_length=500)
    group_name: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=60)
    program_id: UUID | None = None
    cohort_id: UUID | None = None
    team_id: str | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=1000)


class IdpGroupMappingActionRequest(BaseModel):
    institution_id: UUID
    expected_revision: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=1000)


class OutcomeWindowCreateRequest(BaseModel):
    institution_id: UUID
    program_id: UUID
    cohort_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    qualifying_activity_definition: dict = Field(default_factory=dict)
    window_start: datetime
    window_end: datetime


class OutcomeWindowCloseRequest(BaseModel):
    institution_id: UUID
    expected_revision: int = Field(ge=1)


class OutcomeReviewTriggerRequest(BaseModel):
    institution_id: UUID
    configuration_id: UUID | None = None


class RetentionPolicyUpsertRequest(BaseModel):
    institution_id: UUID
    ephemeral_idempotency_days: int = Field(default=30, ge=1)
    audit_ledger_retention_days: int = Field(default=2555, ge=365)
    targets_customer_approved: bool = False
    policy_key: str = Field(default="default", min_length=1, max_length=80)


class RetentionRunRequest(BaseModel):
    institution_id: UUID
    dry_run: bool = True


class ReadinessMeasurementRequest(BaseModel):
    institution_id: UUID
    record_type: str = Field(min_length=1, max_length=40)
    status: str = Field(min_length=1, max_length=30)
    measured_metrics: dict = Field(default_factory=dict)
    targets_customer_approved: bool = False
    evidence_reference: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)


class RolloutDispositionRequest(BaseModel):
    institution_id: UUID
    disposition: str = Field(min_length=1, max_length=30)
    targets_customer_approved: bool = False
    evidence_reference: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=1000)


def _p5_error(session: Session, exc: Exception) -> None:
    session.rollback()
    if isinstance(exc, (AccessDenied, PermissionError)):
        raise HTTPException(403, str(exc))
    if isinstance(exc, (AccessGrantNotFound, IdpMappingNotFound, OutcomeNotFound, LookupError)):
        raise HTTPException(404, "Resource not found.")
    if isinstance(
        exc,
        (
            AccessRevisionConflict,
            IdpMappingRevisionConflict,
            OutcomeConflict,
            ReadinessPolicyBlock,
        ),
    ):
        raise HTTPException(409, str(exc))
    if isinstance(
        exc,
        (
            AccessValidationError,
            OutcomeValidationError,
            ReadinessValidationError,
            ValueError,
        ),
    ):
        raise HTTPException(422, str(exc))
    raise exc


@router.get("/access/group-mappings", tags=["P5 IdP Group Mapping"])
def list_idp_group_mappings_api(
    institution_id: UUID,
    issuer: str | None = None,
    group_name: str | None = None,
    status: str | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    if not scope_allows(
        access,
        institution_id=institution_id,
        required_roles={"access_administrator", "auditor"},
    ):
        raise HTTPException(403, "IdP group mapping visibility requires access_administrator or auditor scope.")
    return list_idp_group_mappings(
        session,
        institution_id=institution_id,
        issuer=issuer,
        group_name=group_name,
        status=status,
    )


@router.post("/access/group-mappings/preview", tags=["P5 IdP Group Mapping"])
def preview_idp_group_mapping_api(
    payload: IdpGroupMappingCreateRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    session.rollback()
    try:
        return preview_idp_group_mapping(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            issuer=payload.issuer,
            group_name=payload.group_name,
            role=payload.role,
            program_id=payload.program_id,
            cohort_id=payload.cohort_id,
            team_id=payload.team_id,
            reason=payload.reason,
            actor_groups=idp_groups,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/access/group-mappings", status_code=201, tags=["P5 IdP Group Mapping"])
def create_idp_group_mapping_api(
    payload: IdpGroupMappingCreateRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    session.rollback()
    try:
        return create_idp_group_mapping_draft(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            issuer=payload.issuer,
            group_name=payload.group_name,
            role=payload.role,
            program_id=payload.program_id,
            cohort_id=payload.cohort_id,
            team_id=payload.team_id,
            reason=payload.reason,
            actor_groups=idp_groups,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/access/group-mappings/{mapping_id}/preview", tags=["P5 IdP Group Mapping"])
def preview_existing_idp_group_mapping_api(
    mapping_id: UUID,
    payload: IdpGroupMappingActionRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    row = session.execute(
        select(IdpGroupMapping).where(
            IdpGroupMapping.institution_id == payload.institution_id,
            IdpGroupMapping.id == mapping_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "Resource not found.")
    issuer_val = row.issuer
    group_val = row.group_name
    role_val = row.role
    prog_val = row.program_id
    cohort_val = row.cohort_id
    team_val = row.team_id
    session.rollback()
    try:
        return preview_idp_group_mapping(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            issuer=issuer_val,
            group_name=group_val,
            role=role_val,
            program_id=prog_val,
            cohort_id=cohort_val,
            team_id=team_val,
            mapping_id=mapping_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
            actor_groups=idp_groups,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/access/group-mappings/{mapping_id}/publish", tags=["P5 IdP Group Mapping"])
def publish_idp_group_mapping_api(
    mapping_id: UUID,
    payload: IdpGroupMappingActionRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    session.rollback()
    try:
        return publish_idp_group_mapping(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            mapping_id=mapping_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
            actor_groups=idp_groups,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/access/group-mappings/{mapping_id}/revoke", tags=["P5 IdP Group Mapping"])
def revoke_idp_group_mapping_api(
    mapping_id: UUID,
    payload: IdpGroupMappingActionRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    session.rollback()
    try:
        return revoke_idp_group_mapping(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            mapping_id=mapping_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.get("/outcome-windows", tags=["P5 Outcomes"])
def list_outcome_windows_api(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    status: str | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    return {
        "items": list_outcome_windows(
            session,
            access=access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
            status=status,
        )
    }


@router.post("/outcome-windows", status_code=201, tags=["P5 Outcomes"])
def create_outcome_window_api(
    payload: OutcomeWindowCreateRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    if not scope_allows(
        access,
        institution_id=payload.institution_id,
        program_id=payload.program_id,
        cohort_id=payload.cohort_id,
        required_roles={"program_owner", "academic_operations_manager"},
    ):
        raise HTTPException(403, "Creating outcome windows requires program_owner or academic_operations_manager scope.")
    session.rollback()
    try:
        return create_outcome_window(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
            cohort_id=payload.cohort_id,
            title=payload.title,
            qualifying_activity_definition=payload.qualifying_activity_definition,
            window_start=payload.window_start,
            window_end=payload.window_end,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/outcome-windows/{window_id}/close", tags=["P5 Outcomes"])
def close_outcome_window_api(
    window_id: UUID,
    payload: OutcomeWindowCloseRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    from backend.app.models.p5_outcomes import OutcomeWindow

    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    win = session.scalar(
        select(OutcomeWindow).where(
            OutcomeWindow.institution_id == payload.institution_id,
            OutcomeWindow.id == window_id,
        )
    )
    if win is None:
        raise HTTPException(404, "Resource not found.")
    if not scope_allows(
        access,
        institution_id=payload.institution_id,
        program_id=win.program_id,
        cohort_id=win.cohort_id,
        required_roles={"program_owner", "academic_operations_manager"},
    ):
        raise HTTPException(403, "Closing outcome windows requires authorized scope.")
    session.rollback()
    try:
        return close_outcome_window(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            window_id=window_id,
            expected_revision=payload.expected_revision,
            access=access,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/outcome-windows/{window_id}/review", status_code=201, tags=["P5 Outcomes"])
def trigger_outcome_review_api(
    window_id: UUID,
    payload: OutcomeReviewTriggerRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    session.rollback()
    try:
        with session.begin():
            return trigger_outcome_review(
                session,
                access=access,
                institution_id=payload.institution_id,
                window_id=window_id,
                configuration_id=payload.configuration_id,
            )
    except Exception as exc:
        _p5_error(session, exc)


@router.get("/outcomes/drilldown", tags=["P5 Outcomes"])
def get_outcome_drilldown_api(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    action: str | None = Query(default=None, max_length=100),
    include_inadequate: bool = True,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    has_scope_role = any(
        g.role in OUTCOME_PERMITTED_ROLES
        and (program_id is None or g.program_id is None or g.program_id == program_id)
        and (cohort_id is None or g.cohort_id is None or g.cohort_id == cohort_id)
        for g in access.grants
    )
    if not has_scope_role:
        raise HTTPException(403, "Outcome drilldown requires authorized role.")
    try:
        return get_outcome_drilldown(
            session,
            access=access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
            action=action,
            include_inadequate=include_inadequate,
            window_start=window_start,
            window_end=window_end,
        )
    except OutcomeValidationError as exc:
        raise HTTPException(422, str(exc))


@router.get("/outcomes/trail", tags=["P5 Outcomes"])
def get_outcome_trail_api(
    institution_id: UUID,
    enrollment_id: UUID | None = None,
    case_id: UUID | None = None,
    intervention_id: UUID | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    try:
        return get_outcome_lifecycle_trail(
            session,
            access=access,
            institution_id=institution_id,
            enrollment_id=enrollment_id,
            case_id=case_id,
            intervention_id=intervention_id,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.get("/outcomes/export", tags=["P5 Outcomes"])
def export_outcomes_api(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    action: str | None = Query(default=None, max_length=100),
    include_inadequate: bool = True,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    export_format: str = Query(default="csv", alias="format"),
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    """Export scoped outcomes in CSV or JSON; enforces current grants + IdP group membership."""
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    if not any(g.role in OUTCOME_PERMITTED_ROLES for g in access.grants):
        raise HTTPException(403, "Outcome export requires authorized role.")
    if program_id is not None and not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        required_roles=OUTCOME_PERMITTED_ROLES,
    ):
        raise HTTPException(403, "Requested program scope is not authorized.")

    if export_format == "json":
        drilldown = get_outcome_drilldown(
            session,
            access=access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
            action=action,
            include_inadequate=include_inadequate,
            window_start=window_start,
            window_end=window_end,
        )
        return drilldown

    if export_format != "csv":
        raise HTTPException(422, "format must be 'csv' or 'json'.")

    csv_body, count, program_ids = export_scoped_outcomes_csv(
        session,
        access=access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        action=action,
        include_inadequate=include_inadequate,
        window_start=window_start,
        window_end=window_end,
    )
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="cohortops-outcomes-export.csv"',
            "X-Export-Count": str(count),
            "X-Scope-Programs": ",".join(program_ids),
            "Cache-Control": "no-store",
        },
    )


@router.get("/readiness", tags=["P5 Readiness"])
def get_readiness_overview_api(
    institution_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    try:
        require_readiness_access(access, institution_id=institution_id, admin=False)
        return get_readiness_overview(session, institution_id=institution_id)
    except Exception as exc:
        _p5_error(session, exc)


@router.put("/readiness/retention-policy", tags=["P5 Readiness"])
def upsert_retention_policy_api(
    payload: RetentionPolicyUpsertRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    try:
        require_readiness_access(access, institution_id=payload.institution_id, admin=True)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    session.rollback()
    try:
        return upsert_retention_policy(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            ephemeral_idempotency_days=payload.ephemeral_idempotency_days,
            audit_ledger_retention_days=payload.audit_ledger_retention_days,
            targets_customer_approved=payload.targets_customer_approved,
            policy_key=payload.policy_key,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/readiness/retention-runs", status_code=201, tags=["P5 Readiness"])
def run_retention_evaluation_api(
    payload: RetentionRunRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    try:
        require_readiness_access(access, institution_id=payload.institution_id, admin=True)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    session.rollback()
    try:
        return run_retention_evaluation(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            dry_run=payload.dry_run,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/readiness/measurements", status_code=201, tags=["P5 Readiness"])
def record_readiness_measurement_api(
    payload: ReadinessMeasurementRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    try:
        require_readiness_access(access, institution_id=payload.institution_id, admin=True)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    session.rollback()
    try:
        return record_readiness_measurement(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            record_type=payload.record_type,
            status=payload.status,
            measured_metrics=payload.measured_metrics,
            targets_customer_approved=payload.targets_customer_approved,
            evidence_reference=payload.evidence_reference,
            notes=payload.notes,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.post("/readiness/rollout-disposition", status_code=201, tags=["P5 Readiness"])
def set_rollout_disposition_api(
    payload: RolloutDispositionRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    access = _access(session, principal, payload.institution_id, idp_groups=idp_groups)
    try:
        require_readiness_access(access, institution_id=payload.institution_id, admin=True)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    session.rollback()
    try:
        return set_rollout_disposition(
            session,
            actor_id=principal.user_id,
            institution_id=payload.institution_id,
            disposition=payload.disposition,
            targets_customer_approved=payload.targets_customer_approved,
            evidence_reference=payload.evidence_reference,
            notes=payload.notes,
        )
    except Exception as exc:
        _p5_error(session, exc)


@router.get("/outcomes/reviews", tags=["P5 Outcomes"])
def list_outcome_reviews_api(
    institution_id: UUID,
    program_id: UUID | None = None,
    cohort_id: UUID | None = None,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    idp_groups: tuple[str, ...] = Depends(get_verified_idp_groups),
):
    """List persisted outcome_review AgentRuns and validated non-causal summaries."""
    access = _access(session, principal, institution_id, idp_groups=idp_groups)
    stmt = (
        select(AgentRun, AgentRunResult)
        .outerjoin(
            AgentRunResult,
            and_(
                AgentRunResult.agent_run_id == AgentRun.id,
                AgentRunResult.institution_id == AgentRun.institution_id,
            ),
        )
        .where(
            AgentRun.institution_id == institution_id,
            AgentRun.capability == "outcome_review",
        )
        .order_by(AgentRun.queued_at.desc())
        .limit(50)
    )
    if program_id is not None:
        stmt = stmt.where(AgentRun.program_id == program_id)
    if cohort_id is not None:
        stmt = stmt.where(AgentRun.cohort_id == cohort_id)

    items = []
    for run, result in session.execute(stmt).all():
        visible, include_traces = _agent_run_visible(session, access, run)
        if not visible:
            continue
        item = {
            "id": str(run.id),
            "institution_id": str(run.institution_id),
            "program_id": str(run.program_id),
            "cohort_id": str(run.cohort_id) if run.cohort_id else None,
            "window_id": run.trigger_reference,
            "window_revision": run.trigger_revision,
            "status": run.status,
            "queued_at": run.queued_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "explanation": result.explanation if result is not None else None,
        }
        if include_traces:
            item["failure_code"] = run.failure_code
            item["configuration_id"] = (
                str(run.configuration_id) if run.configuration_id else None
            )
            item["configuration_revision"] = run.configuration_revision
        items.append(item)

    return {"items": items, "count": len(items)}

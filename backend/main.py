"""FastAPI entry point for AA004 Student Support Case Prioritization."""

import os
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.v1 import router as p1_router
from backend.app.db.session import get_db
from backend.app.models.schemas import StudentCaseInput
from backend.app.models.academic import Program
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.security.oidc import (
    AuthenticatedPrincipal,
    _extract_groups_claim,
    get_current_user,
    reset_request_idp_groups,
    set_request_idp_groups,
    verify_oidc_token,
)
from backend.app.services.scope_service import (
    resolve_effective_access,
    scope_allows,
)
from backend.app.services.audit_service import get_audit_record
from backend.app.services.workflow_service import run_student_support_workflow
from backend.app.services.c02_control_service import consume_workload_quota
from backend.app.services.policy_service import resolve_published_support_policy


app = FastAPI(
    title="AA004 - Student Support Case Prioritization",
    description=(
        "Deterministic, explainable academic support case prioritization MVP."
    ),
    version="1.0.0",
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    incoming = request.headers.get("X-Request-ID")
    try:
        request_id = str(UUID(incoming)) if incoming else str(uuid4())
    except (ValueError, AttributeError):
        request_id = str(uuid4())

    request.state.request_id = request_id
    idp_groups: tuple[str, ...] = ()
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header.split(" ", 1)[1].strip()
        if raw_token:
            try:
                claims = verify_oidc_token(raw_token)
                idp_groups = _extract_groups_claim(claims)
            except Exception:
                idp_groups = ()

    groups_token = set_request_idp_groups(idp_groups)
    try:
        response = await call_next(request)
    finally:
        reset_request_idp_groups(groups_token)
    response.headers["X-Request-ID"] = request_id
    return response


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "case_id": "AA004",
        "service": "Student Support Case Prioritization",
    }


class ScopedWorkflowRequest(BaseModel):
    institution_id: UUID
    program_id: UUID
    student_case: StudentCaseInput


def _require_program_access(session, principal, institution_id, program_id, role):
    program = session.execute(
        select(Program).where(
            Program.id == program_id,
            Program.institution_id == institution_id,
            Program.status == "active",
        )
    ).scalar_one_or_none()

    if program is None:
        raise HTTPException(status_code=404, detail="Resource not found.")

    access = resolve_effective_access(
        session,
        user_id=principal.user_id,
        institution_id=institution_id,
    )

    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles={role},
    ):
        raise HTTPException(status_code=404, detail="Resource not found.")


@app.post("/api/workflows/run")
def run_workflow(
    payload: ScopedWorkflowRequest,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Run the workflow inside the caller's authorized program scope."""

    _require_program_access(
        session,
        principal,
        payload.institution_id,
        payload.program_id,
        "counselor",
    )

    published_revision = session.execute(
        select(ConfigurationRevision)
        .join(
            Configuration,
            Configuration.id == ConfigurationRevision.configuration_id,
        )
        .where(
            Configuration.institution_id == payload.institution_id,
            Configuration.program_id == payload.program_id,
            Configuration.kind == "model",
            Configuration.published_revision == ConfigurationRevision.revision,
            ConfigurationRevision.status == "published",
        )
        .order_by(Configuration.updated_at.desc())
        .limit(1)
    ).scalars().first()

    content = published_revision.content if published_revision else {}
    model_enabled = isinstance(content, dict) and content.get("enabled") is True

    # Charge one unit only when a real Gemini call is configured and ready.
    # Missing/ exhausted quota disables model use, not deterministic workflow.
    gemini_ready = (
        model_enabled
        and os.getenv("LLM_ENABLED", "false").lower() in {"true", "1", "yes"}
        and os.getenv("LLM_PROVIDER", "gemini") == "gemini"
        and bool(os.getenv("GEMINI_API_KEY"))
    )

    if gemini_ready:
        try:
            consume_workload_quota(
                session,
                institution_id=payload.institution_id,
                workload_key="student_support_explanation",
                units=1,
            )
            session.commit()
        except (PermissionError, ValueError):
            session.rollback()
            model_enabled = False
    else:
        model_enabled = False

    try:
        published_policy = resolve_published_support_policy(
            session,
            institution_id=payload.institution_id,
            program_id=payload.program_id,
        )

        result = run_student_support_workflow(
            payload.student_case,
            institution_id=str(payload.institution_id),
            program_id=str(payload.program_id),
            model_capability_enabled=model_enabled,
            model_configuration_id=(
                str(published_revision.configuration_id)
                if published_revision else None
            ),
            model_configuration_revision=(
                published_revision.revision if published_revision else None
            ),
            model_configuration_hash=(
                published_revision.content_hash if published_revision else None
            ),
            support_policy=(published_policy['policy'] if published_policy else None),
            policy_configuration_id=(
                published_policy['configuration_id'] if published_policy else None
            ),
            policy_configuration_revision=(
                published_policy['revision'] if published_policy else None
            ),
            policy_configuration_hash=(
                published_policy['content_hash'] if published_policy else None
            ),
        )
        return result.model_dump(mode="json")
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Workflow execution failed.",
        ) from exc


@app.get("/api/audit/{audit_reference}")
def get_audit(
    audit_reference: str,
    institution_id: UUID,
    program_id: UUID,
    session: Session = Depends(get_db),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
):
    """Retrieve an audit record only within the caller's authorized scope."""

    _require_program_access(
        session,
        principal,
        institution_id,
        program_id,
        "auditor",
    )

    record = get_audit_record(audit_reference)

    if (
        record is None
        or record.get("institution_id") != str(institution_id)
        or record.get("program_id") != str(program_id)
    ):
        raise HTTPException(status_code=404, detail="Audit record not found.")

    return record


# P1 authenticated case operations API
app.include_router(p1_router)

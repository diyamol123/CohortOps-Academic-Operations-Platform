"""Transactional, scope-checked proposal approval."""

from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID

from sqlalchemy import select

from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.cases import SupportCase
from backend.app.models.findings import FindingMembership, FindingRevision
from backend.app.models.learners import Enrollment
from backend.app.models.proposals import (
    Proposal,
    ProposalApproval,
    ProposalApprovalTarget,
)
from backend.app.services.scope_service import resolve_effective_access


class ProposalApprovalError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(message)


def approve_proposal(
    session,
    *,
    proposal_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    expected_revision: int,
    selected_target_ids: list[UUID],
    actor_id: UUID,
    correlation_id: UUID,
):
    """Approve one exact proposal revision and persist its exact target set."""

    if not selected_target_ids:
        raise ProposalApprovalError(422, "At least one target is required.")

    if len(selected_target_ids) != len(set(selected_target_ids)):
        raise ProposalApprovalError(422, "Duplicate targets are not allowed.")

    identity = session.execute(
        select(UserIdentity)
        .where(
            UserIdentity.id == actor_id,
            UserIdentity.status == "active",
        )
        .with_for_update()
    ).scalar_one_or_none()

    if identity is None:
        raise ProposalApprovalError(404, "Resource not found.")

    session.execute(
        select(AccessGrant)
        .where(
            AccessGrant.user_id == actor_id,
            AccessGrant.institution_id == institution_id,
            AccessGrant.status == "active",
        )
        .order_by(AccessGrant.id)
        .with_for_update()
    ).scalars().all()

    access = resolve_effective_access(
        session,
        user_id=actor_id,
        institution_id=institution_id,
    )

    proposal = session.execute(
        select(Proposal)
        .where(
            Proposal.id == proposal_id,
            Proposal.institution_id == institution_id,
            Proposal.program_id == program_id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if proposal is None:
        raise ProposalApprovalError(404, "Resource not found.")

    if proposal.revision != expected_revision:
        raise ProposalApprovalError(409, "Proposal revision conflict.")

    if proposal.status != "draft":
        raise ProposalApprovalError(409, "Proposal is not available for approval.")

    canonical_content = json.dumps(
        proposal.content,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    actual_hash = hashlib.sha256(
        canonical_content.encode("utf-8")
    ).hexdigest()
    if actual_hash != proposal.content_hash:
        raise ProposalApprovalError(
            409, "Proposal content integrity check failed."
        )

    now = datetime.now(timezone.utc)
    if proposal.expires_at is not None:
        expiry = proposal.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= now:
            raise ProposalApprovalError(409, "Proposal has expired.")

    if proposal.finding_id is not None:
        finding_revision = session.execute(
            select(FindingRevision).where(
                FindingRevision.institution_id == institution_id,
                FindingRevision.program_id == program_id,
                FindingRevision.finding_id == proposal.finding_id,
                FindingRevision.revision == proposal.finding_revision,
            )
        ).scalar_one_or_none()

        if finding_revision is None:
            raise ProposalApprovalError(404, "Resource not found.")

        if proposal.kind in {"bulk_assignment", "team_escalation"}:
            role = "academic_operations_manager"
        else:
            role = "program_owner"

        matching_grants = [
            grant for grant in access.grants
            if grant.role == role
            and grant.program_id == program_id
            and (
                (
                    finding_revision.scope_type == "cohort"
                    and grant.cohort_id == finding_revision.cohort_id
                )
                or (
                    finding_revision.scope_type == "program"
                    and grant.cohort_id is None
                )
            )
        ]

        if not matching_grants:
            raise ProposalApprovalError(403, "Approval permission is not available.")

        memberships = session.execute(
            select(FindingMembership.enrollment_id).where(
                FindingMembership.institution_id == institution_id,
                FindingMembership.program_id == program_id,
                FindingMembership.finding_id == proposal.finding_id,
                FindingMembership.finding_revision == proposal.finding_revision,
                FindingMembership.enrollment_id.in_(selected_target_ids),
            )
        ).scalars().all()

        if set(memberships) != set(selected_target_ids):
            raise ProposalApprovalError(
                422, "Every selected target must belong to the exact finding revision."
            )

        enrollments = session.execute(
            select(Enrollment).where(
                Enrollment.institution_id == institution_id,
                Enrollment.program_id == program_id,
                Enrollment.id.in_(selected_target_ids),
            )
        ).scalars().all()

        if len(enrollments) != len(selected_target_ids):
            raise ProposalApprovalError(404, "Resource not found.")

        if finding_revision.scope_type == "cohort":
            if any(
                enrollment.cohort_id != finding_revision.cohort_id
                for enrollment in enrollments
            ):
                raise ProposalApprovalError(422, "Target is outside the finding cohort.")

        if role == "academic_operations_manager":
            for enrollment in enrollments:
                permitted = False
                for grant in matching_grants:
                    if grant.team_id is None:
                        continue
                    case_exists = session.execute(
                        select(SupportCase.id).where(
                            SupportCase.institution_id == institution_id,
                            SupportCase.program_id == program_id,
                            SupportCase.enrollment_id == enrollment.id,
                            SupportCase.team_id == grant.team_id,
                        ).limit(1)
                    ).scalar_one_or_none()
                    if case_exists is not None:
                        permitted = True
                        break
                if not permitted:
                    raise ProposalApprovalError(
                        403, "Every selected case must be within delegated team scope."
                    )

    elif proposal.case_id is not None:
        case = session.execute(
            select(SupportCase)
            .where(
                SupportCase.id == proposal.case_id,
                SupportCase.institution_id == institution_id,
                SupportCase.program_id == program_id,
            )
            .with_for_update()
        ).scalar_one_or_none()

        if case is None:
            raise ProposalApprovalError(404, "Resource not found.")

        if case.revision != proposal.case_revision:
            raise ProposalApprovalError(409, "Case revision conflict.")

        if len(selected_target_ids) != 1 or selected_target_ids[0] != case.enrollment_id:
            raise ProposalApprovalError(422, "Case proposal must target its exact enrollment.")

        permitted = any(
            grant.role == "counselor"
            and grant.program_id in (None, program_id)
            and (
                grant.cohort_id is None
                or grant.cohort_id == session.execute(
                    select(Enrollment.cohort_id).where(
                        Enrollment.id == case.enrollment_id,
                        Enrollment.institution_id == institution_id,
                        Enrollment.program_id == program_id,
                    )
                ).scalar_one_or_none()
            )
            and (
                case.assignee_id == str(actor_id)
                or (
                    grant.team_id is not None
                    and grant.team_id == case.team_id
                )
            )
            for grant in access.grants
        )

        if not permitted:
            raise ProposalApprovalError(403, "Case approval permission is not available.")

    else:
        raise ProposalApprovalError(422, "Proposal has no valid snapshot source.")

    approval = ProposalApproval(
        institution_id=institution_id,
        program_id=program_id,
        proposal_id=proposal.id,
        proposal_revision=proposal.revision,
        proposal_content=proposal.content,
        content_hash=proposal.content_hash,
        finding_id=proposal.finding_id,
        finding_revision=proposal.finding_revision,
        case_id=proposal.case_id,
        case_revision=proposal.case_revision,
        configuration_revision=proposal.configuration_revision,
        approver_id=actor_id,
        expires_at=proposal.expires_at,
        approved_at=now,
        correlation_id=correlation_id,
    )
    session.add(approval)
    session.flush()

    for enrollment_id in selected_target_ids:
        session.add(
            ProposalApprovalTarget(
                institution_id=institution_id,
                program_id=program_id,
                approval_id=approval.id,
                enrollment_id=enrollment_id,
                finding_id=proposal.finding_id,
                finding_revision=proposal.finding_revision,
            )
        )

    proposal.status = "approved"
    proposal.updated_at = now
    session.flush()

    return {
        "status": "approved",
        "proposal_id": str(proposal.id),
        "proposal_revision": proposal.revision,
        "approval_id": str(approval.id),
        "selected_target_ids": [str(item) for item in selected_target_ids],
        "approver_id": str(actor_id),
        "approved_at": now.isoformat(),
        "correlation_id": str(correlation_id),
    }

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
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    LearnerConsent,
)
from backend.app.models.proposals import (
    Proposal,
    ProposalApproval,
    ProposalApprovalTarget,
)
from backend.app.services.configuration_service import (
    resolve_active_outreach_configuration,
)
from backend.app.services.p4_outreach_adapter import (
    destination_matches_allowlist,
)
from backend.app.services.scope_service import resolve_effective_access, scope_allows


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
            and grant.program_id in (None, program_id)
            and (
                (
                    finding_revision.scope_type == "cohort"
                    and (
                        grant.cohort_id == finding_revision.cohort_id
                        or (role == "academic_operations_manager" and grant.cohort_id is None)
                    )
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
            proposed_targets_by_enr = {
                str(t.get("enrollment_id")): t
                for t in (proposal.content.get("targets") or [])
                if isinstance(t, dict)
            }
            for enrollment in enrollments:
                open_case = session.execute(
                    select(SupportCase).where(
                        SupportCase.institution_id == institution_id,
                        SupportCase.program_id == program_id,
                        SupportCase.enrollment_id == enrollment.id,
                        SupportCase.status != "resolved",
                    ).limit(1)
                ).scalar_one_or_none()
                spec = proposed_targets_by_enr.get(str(enrollment.id), {})
                if open_case is not None and open_case.team_id is not None:
                    permitted = any(
                        grant.team_id is None or grant.team_id == open_case.team_id
                        for grant in matching_grants
                    )
                else:
                    target_team = spec.get("target_team_id")
                    permitted = any(
                        grant.team_id is None
                        or (target_team is not None and grant.team_id == target_team)
                        for grant in matching_grants
                    )
                if not permitted:
                    raise ProposalApprovalError(
                        403, "Every selected case must be within delegated team scope."
                    )

    elif proposal.case_id is not None:
        if proposal.kind in {"bulk_assignment", "team_escalation"}:
            proposed_targets = proposal.content.get("targets") or []
            proposed_by_enr = {
                str(t.get("enrollment_id")): t
                for t in proposed_targets
                if isinstance(t, dict)
            }
            if not set(str(tid) for tid in selected_target_ids).issubset(set(proposed_by_enr)):
                raise ProposalApprovalError(
                    422, "Every selected target must match the proposal targets."
                )
            for enr_id in selected_target_ids:
                spec = proposed_by_enr[str(enr_id)]
                enrollment = session.get(Enrollment, enr_id)
                if (
                    enrollment is None
                    or enrollment.institution_id != institution_id
                    or enrollment.program_id != program_id
                ):
                    raise ProposalApprovalError(404, "Resource not found.")
                case_id_str = spec.get("case_id")
                case = None
                if case_id_str:
                    case = session.execute(
                        select(SupportCase)
                        .where(
                            SupportCase.id == UUID(str(case_id_str)),
                            SupportCase.institution_id == institution_id,
                            SupportCase.program_id == program_id,
                        )
                        .with_for_update()
                    ).scalar_one_or_none()
                    if case is None:
                        raise ProposalApprovalError(404, "Resource not found.")
                    if (
                        spec.get("expected_case_revision") is not None
                        and case.revision != spec.get("expected_case_revision")
                    ):
                        raise ProposalApprovalError(409, "Case revision conflict.")
                if not scope_allows(
                    access,
                    institution_id=institution_id,
                    program_id=program_id,
                    cohort_id=enrollment.cohort_id,
                    team_id=case.team_id if case else spec.get("target_team_id"),
                    required_roles={"academic_operations_manager"},
                ):
                    raise ProposalApprovalError(
                        403, "Capacity approval permission is not available."
                    )
        else:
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

            case_cohort_id = session.execute(
                select(Enrollment.cohort_id).where(
                    Enrollment.id == case.enrollment_id,
                    Enrollment.institution_id == institution_id,
                    Enrollment.program_id == program_id,
                )
            ).scalar_one_or_none()

            permitted = any(
                grant.role in {"counselor", "academic_operations_manager"}
                and grant.program_id in (None, program_id)
                and (grant.cohort_id is None or grant.cohort_id == case_cohort_id)
                and (
                    case.assignee_id == str(actor_id)
                    or grant.role == "academic_operations_manager"
                    and grant.team_id in (None, case.team_id)
                    or (
                        grant.role == "counselor"
                        and (
                            grant.team_id is None
                            or (grant.team_id is not None and grant.team_id == case.team_id)
                        )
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

    command_id = None
    if proposal.kind in {"intervention_plan", "bulk_assignment", "team_escalation"}:
        command = _create_bound_action_command(
            session,
            proposal=proposal,
            approval=approval,
            selected_target_ids=selected_target_ids,
            actor_id=actor_id,
            correlation_id=correlation_id,
            now=now,
        )
        command_id = str(command.id)

    return {
        "status": "approved",
        "proposal_id": str(proposal.id),
        "proposal_revision": proposal.revision,
        "approval_id": str(approval.id),
        "command_id": command_id,
        "selected_target_ids": [str(item) for item in selected_target_ids],
        "approver_id": str(actor_id),
        "approved_at": now.isoformat(),
        "correlation_id": str(correlation_id),
    }


def _create_bound_action_command(
    session,
    *,
    proposal: Proposal,
    approval: ProposalApproval,
    selected_target_ids: list[UUID],
    actor_id: UUID,
    correlation_id: UUID,
    now: datetime,
) -> ActionCommand:
    """Persist durable command and per-target outbox rows in the approval transaction."""
    content = proposal.content if isinstance(proposal.content, dict) else {}
    command_type = (
        "intervention_outreach"
        if proposal.kind == "intervention_plan"
        else proposal.kind
    )
    outreach_config_id_raw = content.get("outreach_config_id")
    outreach_rev = content.get("outreach_config_revision")
    outreach_hash = content.get("outreach_content_hash")
    playbook_key = content.get("playbook_key")

    outreach_cfg = None
    if command_type == "intervention_outreach" or playbook_key is not None:
        outreach_cfg = resolve_active_outreach_configuration(
            session,
            institution_id=proposal.institution_id,
            program_id=proposal.program_id,
            configuration_id=outreach_config_id_raw,
            require_exact_revision=outreach_rev,
            require_exact_hash=outreach_hash,
        )
        if outreach_cfg is None:
            raise ProposalApprovalError(
                409,
                "Approved outreach configuration is inactive, revoked, or superseded.",
            )
        playbooks = outreach_cfg["content"]["playbooks"]
        if playbook_key not in playbooks:
            raise ProposalApprovalError(422, "Approved playbook is not configured.")

    command = ActionCommand(
        institution_id=proposal.institution_id,
        program_id=proposal.program_id,
        approval_id=approval.id,
        proposal_id=proposal.id,
        proposal_revision=proposal.revision,
        command_key=f"approval:{approval.id}",
        command_type=command_type,
        status="pending",
        content_hash=proposal.content_hash,
        outreach_config_id=UUID(str(outreach_config_id_raw)) if outreach_config_id_raw else None,
        outreach_config_revision=outreach_rev,
        outreach_content_hash=outreach_hash,
        playbook_key=playbook_key,
        channel=content.get("channel"),
        template_version=content.get("template_version"),
        expires_at=proposal.expires_at,
        created_by=actor_id,
        correlation_id=correlation_id,
        created_at=now,
    )
    session.add(command)
    session.flush()

    target_specs_by_enr = {
        str(t.get("enrollment_id")): t
        for t in (content.get("targets") or [])
        if isinstance(t, dict)
    }

    for enrollment_id in selected_target_ids:
        if command_type == "intervention_outreach":
            spec = content
        else:
            spec = target_specs_by_enr.get(str(enrollment_id), {})
            if not spec:
                raise ProposalApprovalError(
                    422, "Every selected enrollment must exist in proposal target specs."
                )

        case_id_val = spec.get("case_id")
        expected_case_rev = spec.get("expected_case_revision")
        if case_id_val is not None:
            case_row = session.get(SupportCase, UUID(str(case_id_val)))
            if case_row is None:
                raise ProposalApprovalError(404, "Target case not found.")
            if expected_case_rev is not None and case_row.revision != expected_case_rev:
                raise ProposalApprovalError(409, "Target case revision is stale at approval.")

        include_outreach = (
            command_type == "intervention_outreach"
            or (bool(spec.get("include_outreach")) and playbook_key is not None)
        )
        dest = spec.get("recipient_destination")
        if include_outreach and outreach_cfg is not None:
            channel = outreach_cfg["content"]["channel"]
            playbook = outreach_cfg["content"]["playbooks"][playbook_key]
            consent = session.scalar(
                select(LearnerConsent).where(
                    LearnerConsent.institution_id == proposal.institution_id,
                    LearnerConsent.program_id == proposal.program_id,
                    LearnerConsent.enrollment_id == enrollment_id,
                    LearnerConsent.channel == channel,
                )
            )
            dest = dest or (consent.recipient_destination if consent else None)
            if not dest or not destination_matches_allowlist(
                dest, outreach_cfg["content"]["allowed_test_destinations"]
            ):
                raise ProposalApprovalError(
                    422, "Approved synthetic recipient destination is missing or invalid."
                )
            consent_required = (
                outreach_cfg["content"]["consent_policy"] == "required"
                or playbook["requires_consent"] is True
            )
            if consent_required and (consent is None or consent.consent_status != "granted"):
                raise ProposalApprovalError(
                    422, "Active learner consent is required before approving outreach."
                )

        follow_up_days = spec.get("follow_up_days")
        follow_up_due_at = None
        if isinstance(follow_up_days, int) and not isinstance(follow_up_days, bool) and follow_up_days > 0:
            from datetime import timedelta
            follow_up_due_at = now + timedelta(days=follow_up_days)

        session.add(
            ActionCommandTarget(
                institution_id=proposal.institution_id,
                program_id=proposal.program_id,
                command_id=command.id,
                approval_id=approval.id,
                enrollment_id=enrollment_id,
                case_id=UUID(str(case_id_val)) if case_id_val else None,
                expected_case_revision=expected_case_rev,
                target_team_id=spec.get("target_team_id"),
                target_assignee_id=spec.get("target_assignee_id"),
                follow_up_title=spec.get("follow_up_title"),
                follow_up_due_at=follow_up_due_at,
                playbook_key=playbook_key if include_outreach else None,
                channel=content.get("channel") if include_outreach else None,
                template_version=content.get("template_version") if include_outreach else None,
                recipient_destination=dest if include_outreach else None,
                execution_status="pending",
                attempt_count=0,
                provider_idempotency_key=f"p4:{command.id}:{enrollment_id}",
                safe_detail={},
                created_at=now,
                updated_at=now,
            )
        )

    session.flush()
    return command

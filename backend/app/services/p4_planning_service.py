"""P4 intervention planning, consent tracking, and team-capacity services."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.cases import FollowUp, SupportCase
from backend.app.models.findings import FindingMembership, FindingRevision
from backend.app.models.interventions import Intervention
from backend.app.models.learners import Enrollment
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
    LearnerConsent,
)
from backend.app.models.proposals import Proposal
from backend.app.models.teams import Team
from backend.app.services.configuration_service import resolve_active_outreach_configuration
from backend.app.services.p4_outreach_adapter import (
    ALLOWED_OUTREACH_CHANNELS,
    destination_matches_allowlist,
    is_synthetic_destination,
)
from backend.app.services.scope_service import resolve_effective_access, scope_allows


def _now() -> datetime:
    return datetime.now(timezone.utc)


def canonical_content_hash(content: dict) -> str:
    encoded = json.dumps(
        content,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _manager_finding_grants(access, *, program_id: UUID, finding_revision: FindingRevision, role: str):
    return [
        grant for grant in access.grants
        if grant.role == role
        and grant.program_id in (None, program_id)
        and (
            (finding_revision.scope_type == "cohort" and grant.cohort_id in (None, finding_revision.cohort_id))
            or (finding_revision.scope_type == "program" and grant.cohort_id is None)
        )
    ]


def _eligible_counselor_grants(session: Session, *, institution_id: UUID, program_id: UUID, cohort_id: UUID | None = None):
    rows = session.execute(
        select(AccessGrant, UserIdentity)
        .join(UserIdentity, UserIdentity.id == AccessGrant.user_id)
        .where(
            AccessGrant.institution_id == institution_id,
            AccessGrant.status == "active",
            AccessGrant.role == "counselor",
            UserIdentity.status == "active",
        )
    ).all()
    eligible = []
    for grant, identity in rows:
        if grant.program_id not in (None, program_id):
            continue
        if cohort_id is not None and grant.cohort_id not in (None, cohort_id):
            continue
        eligible.append((grant, identity))
    return eligible


def _counselor_can_own(
    session: Session,
    *,
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID,
    assignee_id: str,
    team_id: str | None,
) -> bool:
    try:
        assignee_uuid = UUID(str(assignee_id))
    except (TypeError, ValueError, AttributeError):
        return False
    for grant, _identity in _eligible_counselor_grants(
        session,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
    ):
        if grant.user_id != assignee_uuid:
            continue
        if team_id is not None and grant.team_id not in (None, team_id):
            continue
        return True
    return False


def upsert_learner_consent(
    session: Session,
    *,
    institution_id: UUID,
    program_id: UUID,
    enrollment_id: UUID,
    channel: str,
    consent_status: str,
    recipient_destination: str | None,
    evidence: dict,
    actor_id: UUID,
) -> LearnerConsent:
    """Create or update scoped learner outreach consent."""
    if channel not in ALLOWED_OUTREACH_CHANNELS:
        raise ValueError("Unsupported outreach channel.")
    if consent_status not in {"granted", "denied", "pending", "revoked"}:
        raise ValueError("Unsupported consent status.")

    enrollment = session.scalar(
        select(Enrollment).where(
            Enrollment.id == enrollment_id,
            Enrollment.institution_id == institution_id,
            Enrollment.program_id == program_id,
        )
    )
    if enrollment is None:
        raise LookupError("Enrollment not found in scope.")

    cleaned_destination = None
    if recipient_destination is not None and recipient_destination.strip():
        candidate = recipient_destination.strip()
        if not is_synthetic_destination(candidate):
            raise ValueError("Recipient destination must use a reserved synthetic address.")
        cleaned_destination = candidate

    existing = session.scalar(
        select(LearnerConsent)
        .where(
            LearnerConsent.institution_id == institution_id,
            LearnerConsent.program_id == program_id,
            LearnerConsent.enrollment_id == enrollment_id,
            LearnerConsent.channel == channel,
        )
        .with_for_update()
    )
    now = _now()
    if existing is None:
        consent = LearnerConsent(
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=enrollment_id,
            channel=channel,
            consent_status=consent_status,
            recipient_destination=cleaned_destination,
            evidence=evidence or {},
            revision=1,
            updated_by=actor_id,
            created_at=now,
            updated_at=now,
        )
        session.add(consent)
        session.flush()
        return consent

    existing.consent_status = consent_status
    if cleaned_destination is not None:
        existing.recipient_destination = cleaned_destination
    existing.evidence = evidence or {}
    existing.revision += 1
    existing.updated_by = actor_id
    existing.updated_at = now
    session.flush()
    return existing


def get_team_capacity_summary(
    session: Session,
    *,
    access,
    institution_id: UUID,
    program_id: UUID,
    cohort_id: UUID | None = None,
) -> dict:
    """Compute live scoped team workload, overdue work, eligible owners, and candidates."""
    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        required_roles={
            "academic_operations_manager",
            "program_owner",
            "counselor",
            "auditor",
        },
    ):
        raise PermissionError("Team capacity access is not permitted.")

    outreach_cfg = resolve_active_outreach_configuration(
        session,
        institution_id=institution_id,
        program_id=program_id,
    )
    escalation_policy = (
        outreach_cfg["content"]["escalation_policy"]
        if outreach_cfg is not None
        else {
            "overdue_threshold_hours": 24,
            "max_active_cases_per_counselor": 10,
            "eligible_teams": [],
            "auto_escalation_enabled": False,
        }
    )

    teams = session.scalars(
        select(Team).where(
            Team.institution_id == institution_id,
            Team.program_id == program_id,
            Team.status == "active",
        ).order_by(Team.id)
    ).all()

    case_query = (
        select(SupportCase, Enrollment)
        .join(
            Enrollment,
            (Enrollment.id == SupportCase.enrollment_id)
            & (Enrollment.institution_id == SupportCase.institution_id)
            & (Enrollment.program_id == SupportCase.program_id),
        )
        .where(
            SupportCase.institution_id == institution_id,
            SupportCase.program_id == program_id,
            SupportCase.status != "resolved",
        )
    )
    if cohort_id is not None:
        case_query = case_query.where(Enrollment.cohort_id == cohort_id)

    open_rows = session.execute(case_query).all()
    visible_cases = []
    for case, enr in open_rows:
        if scope_allows(
            access,
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=enr.cohort_id,
            team_id=case.team_id,
            required_roles={
                "academic_operations_manager",
                "program_owner",
                "counselor",
                "auditor",
            },
        ):
            visible_cases.append((case, enr))

    now = _now()
    visible_case_ids = [case.id for case, _ in visible_cases]
    follow_ups = []
    if visible_case_ids:
        follow_ups = session.scalars(
            select(FollowUp).where(
                FollowUp.institution_id == institution_id,
                FollowUp.program_id == program_id,
                FollowUp.case_id.in_(visible_case_ids),
                FollowUp.status.in_(["open", "in_progress"]),
            )
        ).all()

    case_follow_ups: dict[UUID, list[FollowUp]] = {}
    for fu in follow_ups:
        case_follow_ups.setdefault(fu.case_id, []).append(fu)

    counselor_grants = _eligible_counselor_grants(
        session,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
    )

    owner_load: dict[str, int] = {}
    for case, _ in visible_cases:
        if case.assignee_id:
            owner_load[case.assignee_id] = owner_load.get(case.assignee_id, 0) + 1

    eligible_owners = []
    seen_owners = set()
    for grant, identity in counselor_grants:
        key = (str(grant.user_id), grant.team_id)
        if key in seen_owners:
            continue
        seen_owners.add(key)
        uid = str(grant.user_id)
        eligible_owners.append({
            "user_id": uid,
            "subject": identity.subject,
            "team_id": grant.team_id,
            "cohort_id": str(grant.cohort_id) if grant.cohort_id else None,
            "active_case_count": owner_load.get(uid, 0),
        })

    team_summaries = []
    for team in teams:
        team_cases = [(c, e) for c, e in visible_cases if c.team_id == team.id]
        due_count = 0
        overdue_count = 0
        for c, _ in team_cases:
            for fu in case_follow_ups.get(c.id, []):
                if fu.due_at is not None:
                    due_at = fu.due_at if fu.due_at.tzinfo else fu.due_at.replace(tzinfo=timezone.utc)
                    due_count += 1
                    if due_at < now:
                        overdue_count += 1
        team_summaries.append({
            "team_id": team.id,
            "name": team.name,
            "open_cases": len(team_cases),
            "due_follow_ups": due_count,
            "overdue_follow_ups": overdue_count,
            "eligible_counselors": [o for o in eligible_owners if o["team_id"] in (None, team.id)],
        })

    candidates = []
    max_cases = escalation_policy["max_active_cases_per_counselor"]
    for case, enr in visible_cases:
        fus = case_follow_ups.get(case.id, [])
        overdue = [
            fu for fu in fus
            if fu.due_at is not None
            and (fu.due_at if fu.due_at.tzinfo else fu.due_at.replace(tzinfo=timezone.utc)) < now
        ]
        needs_owner = case.assignee_id is None
        overloaded = bool(case.assignee_id and owner_load.get(case.assignee_id, 0) > max_cases)
        if needs_owner or overdue or overloaded:
            suggested_owner = None
            for owner in sorted(eligible_owners, key=lambda o: o["active_case_count"]):
                if owner["cohort_id"] in (None, str(enr.cohort_id)) and owner["team_id"] in (None, case.team_id):
                    if owner["user_id"] != case.assignee_id:
                        suggested_owner = owner
                        break
            candidates.append({
                "case_id": str(case.id),
                "case_revision": case.revision,
                "enrollment_id": str(enr.id),
                "cohort_id": str(enr.cohort_id),
                "current_team_id": case.team_id,
                "current_assignee_id": case.assignee_id,
                "overdue_follow_ups": len(overdue),
                "reason": (
                    "unassigned_case" if needs_owner
                    else "overdue_follow_up" if overdue
                    else "counselor_capacity_exceeded"
                ),
                "suggested_owner": suggested_owner,
            })

    unknown_deliveries = session.scalar(
        select(func.count(ActionCommandTarget.id)).where(
            ActionCommandTarget.institution_id == institution_id,
            ActionCommandTarget.program_id == program_id,
            ActionCommandTarget.execution_status == "unknown_delivery",
        )
    ) or 0

    return {
        "institution_id": str(institution_id),
        "program_id": str(program_id),
        "escalation_policy": escalation_policy,
        "outreach_configured": outreach_cfg is not None,
        "open_cases_total": len(visible_cases),
        "overdue_follow_ups_total": sum(t["overdue_follow_ups"] for t in team_summaries),
        "unknown_delivery_exceptions": unknown_deliveries,
        "teams": team_summaries,
        "eligible_owners": eligible_owners,
        "reassignment_candidates": candidates,
        "ownership_preserved_until_approval": True,
    }


def create_intervention_plan_proposal(
    session: Session,
    *,
    access,
    actor_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    case_id: UUID,
    playbook_key: str,
    recipient_destination: str | None = None,
    outreach_config_id: UUID | None = None,
    expires_at: datetime | None = None,
) -> dict:
    """Create a draft case-level intervention plan binding playbook, case rev, and consent."""
    case = session.scalar(
        select(SupportCase).where(
            SupportCase.id == case_id,
            SupportCase.institution_id == institution_id,
            SupportCase.program_id == program_id,
        )
    )
    if case is None:
        raise LookupError("Case not found in scope.")

    enrollment = session.scalar(
        select(Enrollment).where(
            Enrollment.id == case.enrollment_id,
            Enrollment.institution_id == institution_id,
            Enrollment.program_id == program_id,
        )
    )
    if enrollment is None:
        raise LookupError("Enrollment not found in scope.")

    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=enrollment.cohort_id,
        team_id=case.team_id,
        required_roles={"counselor", "academic_operations_manager"},
    ):
        raise PermissionError("Intervention planning permission is not available.")

    outreach = resolve_active_outreach_configuration(
        session,
        institution_id=institution_id,
        program_id=program_id,
        configuration_id=outreach_config_id,
    )
    if outreach is None:
        raise ValueError("Active published outreach configuration is required.")

    playbooks = outreach["content"]["playbooks"]
    if playbook_key not in playbooks:
        raise ValueError("Selected playbook is not configured in the active outreach profile.")

    playbook = playbooks[playbook_key]
    channel = outreach["content"]["channel"]
    consent = session.scalar(
        select(LearnerConsent).where(
            LearnerConsent.institution_id == institution_id,
            LearnerConsent.program_id == program_id,
            LearnerConsent.enrollment_id == enrollment.id,
            LearnerConsent.channel == channel,
        )
    )

    effective_destination = (
        recipient_destination.strip()
        if isinstance(recipient_destination, str) and recipient_destination.strip()
        else (consent.recipient_destination if consent else None)
    )
    consent_status = consent.consent_status if consent is not None else "pending"
    consent_required = (
        outreach["content"]["consent_policy"] == "required"
        or playbook["requires_consent"] is True
    )

    warnings = []
    if not effective_destination:
        warnings.append("recipient_destination_missing")
    elif not destination_matches_allowlist(
        effective_destination, outreach["content"]["allowed_test_destinations"]
    ):
        raise ValueError("Recipient destination is outside the approved synthetic test allowlist.")

    if consent_required and consent_status != "granted":
        warnings.append(f"consent_{consent_status}")

    latest_brief = session.scalar(
        select(CaseBrief)
        .where(
            CaseBrief.institution_id == institution_id,
            CaseBrief.program_id == program_id,
            CaseBrief.case_id == case.id,
        )
        .order_by(CaseBrief.created_at.desc())
        .limit(1)
    )

    prior_interventions = session.scalars(
        select(Intervention)
        .where(
            Intervention.institution_id == institution_id,
            Intervention.program_id == program_id,
            Intervention.enrollment_id == enrollment.id,
        )
        .order_by(Intervention.created_at.desc())
        .limit(5)
    ).all()

    now = _now()
    expiry = expires_at or (now + timedelta(hours=24))
    if expiry.tzinfo is None or expiry <= now:
        raise ValueError("Proposal expires_at must be a future timezone-aware timestamp.")

    rendered_digest = hashlib.sha256(
        f"{playbook_key}:{outreach['content']['template_version']}:{playbook['message_template']}".encode("utf-8")
    ).hexdigest()

    content = {
        "command_type": "intervention_outreach",
        "case_id": str(case.id),
        "expected_case_revision": case.revision,
        "enrollment_id": str(enrollment.id),
        "playbook_key": playbook_key,
        "playbook_title": playbook["title"],
        "intervention_type": playbook["intervention_type"],
        "channel": channel,
        "template_version": outreach["content"]["template_version"],
        "message_digest": rendered_digest,
        "approved_sender": outreach["content"]["approved_sender"],
        "outreach_config_id": str(outreach["configuration_id"]),
        "outreach_config_revision": outreach["revision"],
        "outreach_content_hash": outreach["content_hash"],
        "recipient_destination": effective_destination,
        "consent_required": consent_required,
        "consent_status_snapshot": consent_status,
        "consent_warnings": warnings,
        "eligible_for_outreach": (not warnings),
        "follow_up_title": f"Follow up: {playbook['title']}",
        "follow_up_days": playbook["follow_up_days"],
        "case_brief_id": str(latest_brief.id) if latest_brief else None,
        "prior_intervention_count": len(prior_interventions),
    }

    proposal = Proposal(
        institution_id=institution_id,
        program_id=program_id,
        kind="intervention_plan",
        revision=1,
        status="draft",
        content=content,
        content_hash=canonical_content_hash(content),
        case_id=case.id,
        case_revision=case.revision,
        configuration_revision=outreach["revision"],
        created_by=actor_id,
        expires_at=expiry,
        created_at=now,
        updated_at=now,
    )
    session.add(proposal)
    session.flush()
    return proposal_json(session, proposal)


def create_capacity_action_proposal(
    session: Session,
    *,
    access,
    actor_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    kind: str,
    finding_id: UUID | None,
    finding_revision: int | None,
    targets: list[dict],
    playbook_key: str | None = None,
    outreach_config_id: UUID | None = None,
    expires_at: datetime | None = None,
) -> dict:
    """Create a reviewable bulk assignment / escalation proposal without mutating cases."""
    if kind not in {"bulk_assignment", "team_escalation"}:
        raise ValueError("Capacity proposal kind must be 'bulk_assignment' or 'team_escalation'.")
    if not targets or len(targets) > 500:
        raise ValueError("Provide 1–500 proposal targets.")

    finding_rev_row = None
    membership_set: set[UUID] = set()
    if finding_id is not None:
        if finding_revision is None or finding_revision < 1:
            raise ValueError("finding_revision must be provided when finding_id is set.")
        finding_rev_row = session.scalar(
            select(FindingRevision).where(
                FindingRevision.institution_id == institution_id,
                FindingRevision.program_id == program_id,
                FindingRevision.finding_id == finding_id,
                FindingRevision.revision == finding_revision,
            )
        )
        if finding_rev_row is None:
            raise LookupError("Finding revision not found in scope.")
        if not _manager_finding_grants(
            access,
            program_id=program_id,
            finding_revision=finding_rev_row,
            role="academic_operations_manager",
        ):
            raise PermissionError("Capacity proposal requires delegated academic_operations_manager access.")
        membership_set = set(
            session.scalars(
                select(FindingMembership.enrollment_id).where(
                    FindingMembership.institution_id == institution_id,
                    FindingMembership.program_id == program_id,
                    FindingMembership.finding_id == finding_id,
                    FindingMembership.finding_revision == finding_revision,
                )
            ).all()
        )
    else:
        if not scope_allows(
            access,
            institution_id=institution_id,
            program_id=program_id,
            required_roles={"academic_operations_manager"},
        ):
            raise PermissionError("Capacity proposal requires delegated academic_operations_manager access.")

    outreach = None
    if playbook_key is not None:
        outreach = resolve_active_outreach_configuration(
            session,
            institution_id=institution_id,
            program_id=program_id,
            configuration_id=outreach_config_id,
        )
        if outreach is None:
            raise ValueError("Active published outreach configuration is required for outreach playbook.")
        if playbook_key not in outreach["content"]["playbooks"]:
            raise ValueError("Selected playbook does not exist in active outreach configuration.")
    else:
        outreach = resolve_active_outreach_configuration(
            session,
            institution_id=institution_id,
            program_id=program_id,
            configuration_id=outreach_config_id,
        )

    normalized_targets = []
    seen_enrollments: set[UUID] = set()
    anchor_case_id = None
    anchor_case_rev = None

    for item in targets:
        enrollment_id = UUID(str(item["enrollment_id"]))
        if enrollment_id in seen_enrollments:
            raise ValueError("Duplicate enrollment targets are not allowed.")
        seen_enrollments.add(enrollment_id)

        if finding_rev_row is not None and enrollment_id not in membership_set:
            raise ValueError("Every target must belong to the exact finding revision.")

        enrollment = session.scalar(
            select(Enrollment).where(
                Enrollment.id == enrollment_id,
                Enrollment.institution_id == institution_id,
                Enrollment.program_id == program_id,
            )
        )
        if enrollment is None:
            raise LookupError("Target enrollment not found in scope.")

        if finding_rev_row is not None and finding_rev_row.scope_type == "cohort":
            if enrollment.cohort_id != finding_rev_row.cohort_id:
                raise ValueError("Target enrollment is outside the finding cohort.")

        case = None
        case_id_raw = item.get("case_id")
        if case_id_raw is not None:
            case = session.scalar(
                select(SupportCase).where(
                    SupportCase.id == UUID(str(case_id_raw)),
                    SupportCase.institution_id == institution_id,
                    SupportCase.program_id == program_id,
                    SupportCase.enrollment_id == enrollment_id,
                )
            )
            if case is None:
                raise LookupError("Target support case not found in scope.")
            if not scope_allows(
                access,
                institution_id=institution_id,
                program_id=program_id,
                cohort_id=enrollment.cohort_id,
                team_id=case.team_id,
                required_roles={"academic_operations_manager"},
            ):
                raise PermissionError("Target case is outside delegated scope.")
            if anchor_case_id is None and finding_rev_row is None:
                anchor_case_id = case.id
                anchor_case_rev = case.revision

        target_team_id = item.get("target_team_id")
        target_assignee_id = item.get("target_assignee_id")
        if not target_team_id and not target_assignee_id:
            raise ValueError("Each target must propose a target_team_id or target_assignee_id.")

        if target_team_id is not None:
            team = session.scalar(
                select(Team).where(
                    Team.institution_id == institution_id,
                    Team.program_id == program_id,
                    Team.id == target_team_id,
                    Team.status == "active",
                )
            )
            if team is None:
                raise ValueError("Proposed target_team_id is inactive or missing.")

        if target_assignee_id is not None:
            if not _counselor_can_own(
                session,
                institution_id=institution_id,
                program_id=program_id,
                cohort_id=enrollment.cohort_id,
                assignee_id=str(target_assignee_id),
                team_id=target_team_id,
            ):
                raise ValueError("Proposed assignee does not hold an active counselor grant in target scope.")

        recipient_destination = item.get("recipient_destination")
        if playbook_key is not None and recipient_destination:
            if not destination_matches_allowlist(
                str(recipient_destination), outreach["content"]["allowed_test_destinations"]
            ):
                raise ValueError("Recipient destination is outside approved synthetic test destinations.")

        normalized_targets.append({
            "enrollment_id": str(enrollment_id),
            "case_id": str(case.id) if case is not None else None,
            "expected_case_revision": case.revision if case is not None else None,
            "target_team_id": target_team_id,
            "target_assignee_id": str(target_assignee_id) if target_assignee_id is not None else None,
            "follow_up_title": item.get("follow_up_title"),
            "follow_up_days": item.get("follow_up_days"),
            "include_outreach": bool(item.get("include_outreach", playbook_key is not None)),
            "recipient_destination": recipient_destination.strip() if isinstance(recipient_destination, str) and recipient_destination.strip() else None,
        })

    if finding_rev_row is None and anchor_case_id is None:
        raise ValueError("Capacity proposal requires either finding_id or at least one existing case target.")

    now = _now()
    expiry = expires_at or (now + timedelta(hours=24))
    if expiry.tzinfo is None or expiry <= now:
        raise ValueError("Proposal expires_at must be a future timezone-aware timestamp.")

    cfg_revision = outreach["revision"] if outreach is not None else 1
    content = {
        "command_type": kind,
        "finding_id": str(finding_id) if finding_id is not None else None,
        "finding_revision": finding_revision,
        "targets": normalized_targets,
        "playbook_key": playbook_key,
        "channel": outreach["content"]["channel"] if outreach is not None else None,
        "template_version": outreach["content"]["template_version"] if outreach is not None else None,
        "outreach_config_id": str(outreach["configuration_id"]) if outreach is not None else None,
        "outreach_config_revision": outreach["revision"] if outreach is not None else None,
        "outreach_content_hash": outreach["content_hash"] if outreach is not None else None,
        "ownership_preserved_until_approval": True,
    }

    proposal = Proposal(
        institution_id=institution_id,
        program_id=program_id,
        kind=kind,
        revision=1,
        status="draft",
        content=content,
        content_hash=canonical_content_hash(content),
        finding_id=finding_id,
        finding_revision=finding_revision,
        case_id=anchor_case_id,
        case_revision=anchor_case_rev,
        configuration_revision=cfg_revision,
        created_by=actor_id,
        expires_at=expiry,
        created_at=now,
        updated_at=now,
    )
    session.add(proposal)
    session.flush()
    return proposal_json(session, proposal)


def proposal_json(session: Session, proposal: Proposal) -> dict:
    commands = session.scalars(
        select(ActionCommand).where(
            ActionCommand.institution_id == proposal.institution_id,
            ActionCommand.program_id == proposal.program_id,
            ActionCommand.proposal_id == proposal.id,
        ).order_by(ActionCommand.created_at.desc())
    ).all()
    return {
        "id": str(proposal.id),
        "institution_id": str(proposal.institution_id),
        "program_id": str(proposal.program_id),
        "kind": proposal.kind,
        "revision": proposal.revision,
        "status": proposal.status,
        "content": proposal.content,
        "content_hash": proposal.content_hash,
        "finding_id": str(proposal.finding_id) if proposal.finding_id else None,
        "finding_revision": proposal.finding_revision,
        "case_id": str(proposal.case_id) if proposal.case_id else None,
        "case_revision": proposal.case_revision,
        "configuration_revision": proposal.configuration_revision,
        "expires_at": proposal.expires_at.isoformat() if proposal.expires_at else None,
        "created_at": proposal.created_at.isoformat(),
        "commands": [command_summary_json(session, cmd) for cmd in commands],
    }


def command_summary_json(session: Session, command: ActionCommand) -> dict:
    targets = session.scalars(
        select(ActionCommandTarget).where(
            ActionCommandTarget.institution_id == command.institution_id,
            ActionCommandTarget.program_id == command.program_id,
            ActionCommandTarget.command_id == command.id,
        ).order_by(ActionCommandTarget.created_at.asc(), ActionCommandTarget.id.asc())
    ).all()

    status_counts: dict[str, int] = {}
    target_items = []
    for target in targets:
        status_counts[target.execution_status] = status_counts.get(target.execution_status, 0) + 1
        attempts = session.scalars(
            select(InterventionDeliveryAttempt).where(
                InterventionDeliveryAttempt.institution_id == command.institution_id,
                InterventionDeliveryAttempt.command_target_id == target.id,
            ).order_by(InterventionDeliveryAttempt.recorded_at.asc(), InterventionDeliveryAttempt.id.asc())
        ).all()
        target_items.append({
            "id": str(target.id),
            "enrollment_id": str(target.enrollment_id),
            "case_id": str(target.case_id) if target.case_id else None,
            "expected_case_revision": target.expected_case_revision,
            "target_team_id": target.target_team_id,
            "target_assignee_id": target.target_assignee_id,
            "playbook_key": target.playbook_key,
            "channel": target.channel,
            "execution_status": target.execution_status,
            "attempt_count": target.attempt_count,
            "provider_idempotency_key": target.provider_idempotency_key,
            "provider_correlation_id": target.provider_correlation_id,
            "intervention_id": str(target.intervention_id) if target.intervention_id else None,
            "failure_code": target.failure_code,
            "safe_detail": target.safe_detail,
            "executed_at": target.executed_at.isoformat() if target.executed_at else None,
            "reconciled_by": str(target.reconciled_by) if target.reconciled_by else None,
            "reconciled_at": target.reconciled_at.isoformat() if target.reconciled_at else None,
            "reconciliation_outcome": target.execution_status if target.reconciled_at else None,
            "reconciliation_note": target.reconciliation_note,
            "attempts": [
                {
                    "id": str(att.id),
                    "attempt_number": att.attempt_number,
                    "phase": att.phase,
                    "worker_lease_id": att.worker_lease_id,
                    "provider_correlation_id": att.provider_correlation_id,
                    "failure_code": att.failure_code,
                    "safe_detail": att.safe_detail,
                    "correlation_id": str(att.correlation_id),
                    "recorded_at": att.recorded_at.isoformat(),
                }
                for att in attempts
            ],
        })

    return {
        "id": str(command.id),
        "approval_id": str(command.approval_id),
        "proposal_id": str(command.proposal_id),
        "proposal_revision": command.proposal_revision,
        "command_key": command.command_key,
        "command_type": command.command_type,
        "status": command.status,
        "content_hash": command.content_hash,
        "outreach_config_id": str(command.outreach_config_id) if command.outreach_config_id else None,
        "outreach_config_revision": command.outreach_config_revision,
        "playbook_key": command.playbook_key,
        "channel": command.channel,
        "template_version": command.template_version,
        "expires_at": command.expires_at.isoformat() if command.expires_at else None,
        "created_at": command.created_at.isoformat(),
        "completed_at": command.completed_at.isoformat() if command.completed_at else None,
        "status_counts": status_counts,
        "targets": target_items,
    }

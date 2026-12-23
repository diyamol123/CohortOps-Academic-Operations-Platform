"""Crash-safe, leased, idempotent dispatcher and reconciliation worker for P4 commands."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Program
from backend.app.models.access import UserIdentity
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.interventions import Intervention
from backend.app.models.learners import Enrollment
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
    LearnerConsent,
)
from backend.app.models.proposals import ProposalApproval
from backend.app.models.teams import Team
from backend.app.services.case_service import create_follow_up, create_support_case
from backend.app.services.configuration_service import resolve_active_outreach_configuration
from backend.app.services.p4_outreach_adapter import (
    P4OutreachError,
    P4OutreachTimeoutError,
    destination_matches_allowlist,
    dispatch_to_outreach_channel,
    reconcile_outreach_channel,
)
from backend.app.services.p4_planning_service import (
    _counselor_can_own,
    command_summary_json,
)
from backend.app.services.scope_service import resolve_effective_access, scope_allows


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _append_case_event(
    session: Session,
    *,
    case: SupportCase,
    event_type: str,
    from_status: str,
    to_status: str,
    actor_id: str,
    reason: str,
    event_data: dict,
    now: datetime,
) -> CaseEvent:
    case.revision += 1
    case.updated_at = now
    event = CaseEvent(
        id=uuid4(),
        institution_id=case.institution_id,
        program_id=case.program_id,
        case_id=case.id,
        revision=case.revision,
        event_type=event_type,
        from_status=from_status,
        to_status=to_status,
        actor_id=actor_id,
        reason=reason[:1000],
        event_data=event_data,
        occurred_at=now,
    )
    session.add(event)
    session.flush()
    return event


def _record_attempt(
    session: Session,
    *,
    target: ActionCommandTarget,
    attempt_number: int,
    phase: str,
    worker_lease_id: str | None,
    provider_correlation_id: str | None,
    failure_code: str | None,
    safe_detail: dict,
    correlation_id: UUID,
    now: datetime,
) -> None:
    session.add(
        InterventionDeliveryAttempt(
            institution_id=target.institution_id,
            program_id=target.program_id,
            command_id=target.command_id,
            command_target_id=target.id,
            intervention_id=target.intervention_id,
            attempt_number=attempt_number,
            phase=phase,
            worker_lease_id=worker_lease_id,
            provider_idempotency_key=target.provider_idempotency_key,
            provider_correlation_id=provider_correlation_id,
            failure_code=failure_code[:80] if failure_code else None,
            safe_detail=safe_detail,
            correlation_id=correlation_id,
            recorded_at=now,
        )
    )


def _refresh_command_status(session: Session, command: ActionCommand, now: datetime) -> str:
    session.flush()
    statuses = session.scalars(
        select(ActionCommandTarget.execution_status).where(
            ActionCommandTarget.institution_id == command.institution_id,
            ActionCommandTarget.program_id == command.program_id,
            ActionCommandTarget.command_id == command.id,
        )
    ).all()
    if not statuses:
        command.status = "failed"
        command.completed_at = now
        return command.status

    status_set = set(statuses)
    if "in_flight" in status_set:
        command.status = "in_flight"
        return command.status
    if "pending" in status_set:
        command.status = "in_flight" if len(status_set) > 1 else "pending"
        return command.status

    if "unknown_delivery" in status_set:
        command.status = "unknown_reconciliation"
        return command.status

    if status_set == {"confirmed"}:
        command.status = "completed"
    elif status_set == {"cancelled"}:
        command.status = "cancelled"
    elif "confirmed" in status_set:
        command.status = "partial"
    else:
        command.status = "failed"
    command.completed_at = now
    return command.status


def _expire_stale_leases(session_factory, now: datetime) -> int:
    """Move expired in-flight outreach targets to unknown_delivery so they cannot blindly double-send."""
    expired_count = 0
    with session_factory() as session:
        with session.begin():
            stale = session.execute(
                select(ActionCommandTarget)
                .where(
                    ActionCommandTarget.execution_status == "in_flight",
                    ActionCommandTarget.lease_expires_at.is_not(None),
                    ActionCommandTarget.lease_expires_at <= now,
                )
                .with_for_update(skip_locked=True)
            ).scalars().all()
            for target in stale:
                command = session.get(ActionCommand, target.command_id)
                target.execution_status = "unknown_delivery"
                target.failure_code = "worker_lease_expired_in_flight"
                target.safe_detail = {"reconciliation_required": True, "reason": "lease_expired"}
                target.lease_owner = None
                target.lease_expires_at = None
                target.updated_at = now
                if target.intervention_id is not None:
                    intervention = session.get(Intervention, target.intervention_id)
                    if intervention is not None:
                        intervention.delivery_status = "unknown"
                        intervention.delivery_detail = {"reconciliation_required": True}
                        intervention.updated_at = now
                _record_attempt(
                    session,
                    target=target,
                    attempt_number=target.attempt_count,
                    phase="timeout_unknown",
                    worker_lease_id=None,
                    provider_correlation_id=target.provider_correlation_id,
                    failure_code="worker_lease_expired_in_flight",
                    safe_detail={"reason": "lease_expired"},
                    correlation_id=command.correlation_id if command else uuid4(),
                    now=now,
                )
                if command is not None:
                    _refresh_command_status(session, command, now)
                expired_count += 1
    return expired_count


def _reject_pre_dispatch(
    session: Session,
    *,
    command: ActionCommand,
    target: ActionCommandTarget,
    execution_status: str,
    failure_code: str,
    now: datetime,
) -> dict:
    target.execution_status = execution_status
    target.failure_code = failure_code
    target.safe_detail = {"rejected_at": now.isoformat(), "reason": failure_code}
    target.executed_at = now
    target.updated_at = now
    _record_attempt(
        session,
        target=target,
        attempt_number=target.attempt_count,
        phase="rejected_pre_dispatch",
        worker_lease_id=None,
        provider_correlation_id=None,
        failure_code=failure_code,
        safe_detail={"reason": failure_code},
        correlation_id=command.correlation_id,
        now=now,
    )
    _refresh_command_status(session, command, now)
    return {"target_id": str(target.id), "execution_status": execution_status, "failure_code": failure_code}


def _apply_case_work_for_target(
    session: Session,
    *,
    command: ActionCommand,
    approval: ProposalApproval,
    target: ActionCommandTarget,
    case: SupportCase | None,
    actor_str: str,
    now: datetime,
) -> SupportCase | None:
    """Create or reassign support cases and optional follow-ups atomically at dispatch time."""
    if case is None and (target.target_team_id is not None or target.target_assignee_id is not None):
        case = create_support_case(
            session,
            institution_id=target.institution_id,
            program_id=target.program_id,
            enrollment_id=target.enrollment_id,
            concern="Two consecutive missed milestones",
            actor_id=actor_str,
            correlation_id=command.correlation_id,
        )
        target.case_id = case.id

    if case is not None and (target.target_team_id is not None or target.target_assignee_id is not None):
        old_status = case.status
        old_team = case.team_id
        old_assignee = case.assignee_id
        if target.target_team_id is not None:
            case.team_id = target.target_team_id
        if target.target_assignee_id is not None:
            case.assignee_id = target.target_assignee_id
        if case.status == "new":
            case.status = "assigned"
        event_type = "escalated" if command.command_type == "team_escalation" else "reassigned"
        if old_status == "new":
            event_type = "assign"
        _append_case_event(
            session,
            case=case,
            event_type=event_type,
            from_status=old_status,
            to_status=case.status,
            actor_id=actor_str,
            reason=f"Executed approved {command.command_type} command.",
            event_data={
                "command_id": str(command.id),
                "approval_id": str(approval.id),
                "old_team_id": old_team,
                "new_team_id": case.team_id,
                "old_assignee_id": old_assignee,
                "new_assignee_id": case.assignee_id,
            },
            now=now,
        )

    if case is not None and target.follow_up_title:
        if case.status in {"assigned", "in_progress"}:
            create_follow_up(
                session,
                case_id=case.id,
                institution_id=case.institution_id,
                program_id=case.program_id,
                expected_revision=case.revision,
                title=target.follow_up_title,
                actor_id=actor_str,
                owner_id=target.target_assignee_id or case.assignee_id,
                due_at=_ensure_tz(target.follow_up_due_at),
                correlation_id=command.correlation_id,
            )
        elif case.status in {"new", "awaiting_follow_up"}:
            follow_up_id = uuid4()
            old_status = case.status
            session.add(
                FollowUp(
                    id=follow_up_id,
                    institution_id=case.institution_id,
                    program_id=case.program_id,
                    case_id=case.id,
                    title=target.follow_up_title[:200],
                    status="open",
                    owner_id=target.target_assignee_id or case.assignee_id,
                    due_at=_ensure_tz(target.follow_up_due_at),
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            case.status = "awaiting_follow_up"
            _append_case_event(
                session,
                case=case,
                event_type="follow_up_scheduled",
                from_status=old_status,
                to_status="awaiting_follow_up",
                actor_id=actor_str,
                reason="Follow-up scheduled from approved intervention command.",
                event_data={
                    "command_id": str(command.id),
                    "follow_up_id": str(follow_up_id),
                    "correlation_id": str(command.correlation_id),
                },
                now=now,
            )

    return case


def execute_single_target(
    target_id: UUID,
    session_factory=None,
    *,
    worker_id: str | None = None,
    lease_seconds: int = 60,
) -> dict:
    """Execute one approved ActionCommandTarget with lease and fail-closed guards."""
    session_factory = session_factory or get_session_factory()
    lease_id = worker_id or f"p4-worker-{uuid4().hex[:8]}"
    now = _now()
    dispatch_payload: dict | None = None

    with session_factory() as session:
        with session.begin():
            target = session.scalar(
                select(ActionCommandTarget)
                .where(ActionCommandTarget.id == target_id)
                .with_for_update(skip_locked=True)
            )
            if target is None:
                return {"target_id": str(target_id), "execution_status": "locked_or_missing"}
            if target.execution_status != "pending":
                return {"target_id": str(target_id), "execution_status": target.execution_status}

            command = session.scalar(
                select(ActionCommand)
                .where(
                    ActionCommand.id == target.command_id,
                    ActionCommand.institution_id == target.institution_id,
                )
                .with_for_update()
            )
            approval = session.get(ProposalApproval, target.approval_id)
            if command is None or approval is None:
                target.execution_status = "failed"
                target.failure_code = "approval_missing"
                return {"target_id": str(target.id), "execution_status": "failed"}

            if command.expires_at is not None and _ensure_tz(command.expires_at) <= now:
                return _reject_pre_dispatch(
                    session,
                    command=command,
                    target=target,
                    execution_status="rejected_stale",
                    failure_code="approval_expired",
                    now=now,
                )

            program = session.scalar(
                select(Program).where(
                    Program.id == target.program_id,
                    Program.institution_id == target.institution_id,
                    Program.status == "active",
                )
            )
            if program is None:
                return _reject_pre_dispatch(
                    session,
                    command=command,
                    target=target,
                    execution_status="rejected_scope",
                    failure_code="program_inactive",
                    now=now,
                )

            approver_identity = session.scalar(
                select(UserIdentity).where(
                    UserIdentity.id == approval.approver_id,
                    UserIdentity.status == "active",
                )
            )
            if approver_identity is None:
                return _reject_pre_dispatch(
                    session,
                    command=command,
                    target=target,
                    execution_status="rejected_revoked",
                    failure_code="approver_inactive",
                    now=now,
                )

            access = resolve_effective_access(
                session,
                user_id=approval.approver_id,
                institution_id=target.institution_id,
            )
            enrollment = session.scalar(
                select(Enrollment).where(
                    Enrollment.id == target.enrollment_id,
                    Enrollment.institution_id == target.institution_id,
                    Enrollment.program_id == target.program_id,
                )
            )
            if enrollment is None:
                return _reject_pre_dispatch(
                    session,
                    command=command,
                    target=target,
                    execution_status="rejected_scope",
                    failure_code="enrollment_missing",
                    now=now,
                )

            case = None
            if target.case_id is not None:
                case = session.scalar(
                    select(SupportCase)
                    .where(
                        SupportCase.id == target.case_id,
                        SupportCase.institution_id == target.institution_id,
                        SupportCase.program_id == target.program_id,
                    )
                    .with_for_update()
                )
                if case is None or case.status == "resolved":
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_stale",
                        failure_code="case_unavailable_or_resolved",
                        now=now,
                    )
                if (
                    target.expected_case_revision is not None
                    and case.revision != target.expected_case_revision
                ):
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_stale",
                        failure_code="stale_case_revision",
                        now=now,
                    )

            required_roles = (
                {"academic_operations_manager"}
                if command.command_type in {"bulk_assignment", "team_escalation"}
                else {"counselor", "academic_operations_manager"}
            )
            if not scope_allows(
                access,
                institution_id=target.institution_id,
                program_id=target.program_id,
                cohort_id=enrollment.cohort_id,
                team_id=case.team_id if case else target.target_team_id,
                required_roles=required_roles,
            ):
                return _reject_pre_dispatch(
                    session,
                    command=command,
                    target=target,
                    execution_status="rejected_revoked",
                    failure_code="approver_scope_revoked",
                    now=now,
                )

            if target.target_team_id is not None:
                team = session.scalar(
                    select(Team).where(
                        Team.institution_id == target.institution_id,
                        Team.program_id == target.program_id,
                        Team.id == target.target_team_id,
                        Team.status == "active",
                    )
                )
                if team is None:
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_scope",
                        failure_code="target_team_inactive",
                        now=now,
                    )

            if target.target_assignee_id is not None:
                if not _counselor_can_own(
                    session,
                    institution_id=target.institution_id,
                    program_id=target.program_id,
                    cohort_id=enrollment.cohort_id,
                    assignee_id=target.target_assignee_id,
                    team_id=target.target_team_id or (case.team_id if case else None),
                ):
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_scope",
                        failure_code="target_assignee_ineligible",
                        now=now,
                    )

            has_outreach = (
                command.command_type == "intervention_outreach"
                or target.playbook_key is not None
            )
            if has_outreach:
                try:
                    outreach = resolve_active_outreach_configuration(
                        session,
                        institution_id=target.institution_id,
                        program_id=target.program_id,
                        configuration_id=command.outreach_config_id,
                        require_exact_revision=command.outreach_config_revision,
                        require_exact_hash=command.outreach_content_hash,
                    )
                except Exception:
                    outreach = None
                if outreach is None:
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_revoked",
                        failure_code="outreach_configuration_inactive",
                        now=now,
                    )

                playbooks = outreach["content"]["playbooks"]
                playbook_key = target.playbook_key or command.playbook_key
                if playbook_key not in playbooks:
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_scope",
                        failure_code="playbook_unavailable",
                        now=now,
                    )
                playbook = playbooks[playbook_key]
                channel = outreach["content"]["channel"]
                consent = session.scalar(
                    select(LearnerConsent).where(
                        LearnerConsent.institution_id == target.institution_id,
                        LearnerConsent.program_id == target.program_id,
                        LearnerConsent.enrollment_id == target.enrollment_id,
                        LearnerConsent.channel == channel,
                    )
                )
                consent_required = (
                    outreach["content"]["consent_policy"] == "required"
                    or playbook["requires_consent"] is True
                )
                if consent_required and (consent is None or consent.consent_status != "granted"):
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_consent",
                        failure_code="consent_missing_or_revoked",
                        now=now,
                    )
                dest = target.recipient_destination or (consent.recipient_destination if consent else None)
                if not dest or not destination_matches_allowlist(
                    dest, outreach["content"]["allowed_test_destinations"]
                ):
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_scope",
                        failure_code="destination_not_allowed",
                        now=now,
                    )
                if consent is not None and consent.recipient_destination and dest != consent.recipient_destination:
                    return _reject_pre_dispatch(
                        session,
                        command=command,
                        target=target,
                        execution_status="rejected_consent",
                        failure_code="destination_changed_since_approval",
                        now=now,
                    )

                case = _apply_case_work_for_target(
                    session,
                    command=command,
                    approval=approval,
                    target=target,
                    case=case,
                    actor_str=str(approval.approver_id),
                    now=now,
                )

                intervention = None
                if target.intervention_id is not None:
                    intervention = session.get(Intervention, target.intervention_id)
                if intervention is None:
                    intervention = Intervention(
                        institution_id=target.institution_id,
                        program_id=target.program_id,
                        approval_id=approval.id,
                        enrollment_id=target.enrollment_id,
                        case_id=case.id if case is not None else target.case_id,
                        intervention_type=playbook["intervention_type"],
                        consent_status="granted" if consent is not None else "not_required",
                        consent_evidence={
                            "channel": channel,
                            "consent_revision": consent.revision if consent else None,
                            "playbook_key": playbook_key,
                        },
                        command_correlation_id=str(command.correlation_id),
                        delivery_status="in_flight",
                        delivery_detail={"adapter": outreach["content"]["adapter"]},
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(intervention)
                    session.flush()
                    target.intervention_id = intervention.id

                target.execution_status = "in_flight"
                target.lease_owner = lease_id
                target.leased_at = now
                target.lease_expires_at = now + timedelta(seconds=lease_seconds)
                target.attempt_count += 1
                target.updated_at = now
                _record_attempt(
                    session,
                    target=target,
                    attempt_number=target.attempt_count,
                    phase="started",
                    worker_lease_id=lease_id,
                    provider_correlation_id=None,
                    failure_code=None,
                    safe_detail={
                        "adapter": outreach["content"]["adapter"],
                        "channel": channel,
                        "playbook_key": playbook_key,
                        "template_version": outreach["content"]["template_version"],
                    },
                    correlation_id=command.correlation_id,
                    now=now,
                )
                _refresh_command_status(session, command, now)

                dispatch_payload = {
                    "provider_idempotency_key": target.provider_idempotency_key,
                    "channel": channel,
                    "adapter": outreach["content"]["adapter"],
                    "approved_sender": outreach["content"]["approved_sender"],
                    "recipient_destination": dest,
                    "allowed_test_destinations": list(outreach["content"]["allowed_test_destinations"]),
                    "template_version": outreach["content"]["template_version"],
                    "playbook_key": playbook_key,
                    "credential": outreach["credential"],
                    "endpoint": outreach["content"].get("endpoint"),
                }
            else:
                case = _apply_case_work_for_target(
                    session,
                    command=command,
                    approval=approval,
                    target=target,
                    case=case,
                    actor_str=str(approval.approver_id),
                    now=now,
                )
                target.execution_status = "confirmed"
                target.attempt_count += 1
                target.executed_at = now
                target.updated_at = now
                _record_attempt(
                    session,
                    target=target,
                    attempt_number=target.attempt_count,
                    phase="confirmed",
                    worker_lease_id=lease_id,
                    provider_correlation_id=None,
                    failure_code=None,
                    safe_detail={"command_type": command.command_type},
                    correlation_id=command.correlation_id,
                    now=now,
                )
                _refresh_command_status(session, command, now)
                return {
                    "target_id": str(target.id),
                    "execution_status": "confirmed",
                    "case_id": str(case.id) if case else None,
                }

    # Execute external/controlled outreach adapter outside the DB lock transaction.
    outcome = "timeout_unknown"
    provider_corr = None
    failure_code = None
    try:
        adapter_res = dispatch_to_outreach_channel(**dispatch_payload)
        outcome = "confirmed"
        provider_corr = adapter_res.get("provider_correlation_id")
    except P4OutreachTimeoutError as exc:
        outcome = "timeout_unknown"
        provider_corr = exc.provider_correlation_id
        failure_code = exc.code
    except P4OutreachError as exc:
        outcome = "permanent_failed"
        failure_code = exc.code
    except Exception:
        outcome = "timeout_unknown"
        failure_code = "provider_ambiguous_failure"

    finish_now = _now()
    with session_factory() as session:
        with session.begin():
            target = session.scalar(
                select(ActionCommandTarget)
                .where(ActionCommandTarget.id == target_id)
                .with_for_update()
            )
            if target is None or target.execution_status != "in_flight" or target.lease_owner != lease_id:
                return {"target_id": str(target_id), "execution_status": "lease_lost"}

            command = session.scalar(
                select(ActionCommand)
                .where(ActionCommand.id == target.command_id)
                .with_for_update()
            )
            intervention = (
                session.scalar(
                    select(Intervention)
                    .where(Intervention.id == target.intervention_id)
                    .with_for_update()
                )
                if target.intervention_id else None
            )
            case = (
                session.scalar(
                    select(SupportCase)
                    .where(SupportCase.id == target.case_id)
                    .with_for_update()
                )
                if target.case_id else None
            )

            target.lease_owner = None
            target.lease_expires_at = None
            target.provider_correlation_id = provider_corr
            target.updated_at = finish_now

            if outcome == "confirmed":
                target.execution_status = "confirmed"
                target.failure_code = None
                target.executed_at = finish_now
                target.safe_detail = {
                    "channel": dispatch_payload["channel"],
                    "adapter": dispatch_payload["adapter"],
                    "template_version": dispatch_payload["template_version"],
                }
                if intervention is not None:
                    intervention.delivery_status = "delivered"
                    intervention.provider_correlation_id = provider_corr
                    intervention.delivered_at = finish_now
                    intervention.updated_at = finish_now
                    intervention.delivery_detail = {
                        "channel": dispatch_payload["channel"],
                        "adapter": dispatch_payload["adapter"],
                        "template_version": dispatch_payload["template_version"],
                    }
                _record_attempt(
                    session,
                    target=target,
                    attempt_number=target.attempt_count,
                    phase="confirmed",
                    worker_lease_id=lease_id,
                    provider_correlation_id=provider_corr,
                    failure_code=None,
                    safe_detail={"channel": dispatch_payload["channel"]},
                    correlation_id=command.correlation_id,
                    now=finish_now,
                )
                if case is not None:
                    _append_case_event(
                        session,
                        case=case,
                        event_type="intervention_delivered",
                        from_status=case.status,
                        to_status=case.status,
                        actor_id=str(command.created_by),
                        reason="Controlled outreach delivery confirmed.",
                        event_data={
                            "command_id": str(command.id),
                            "intervention_id": str(intervention.id) if intervention else None,
                            "channel": dispatch_payload["channel"],
                            "provider_correlation_id": provider_corr,
                        },
                        now=finish_now,
                    )
            elif outcome == "timeout_unknown":
                target.execution_status = "unknown_delivery"
                target.failure_code = failure_code
                target.safe_detail = {
                    "reconciliation_required": True,
                    "channel": dispatch_payload["channel"],
                    "safe_reason": failure_code,
                }
                if intervention is not None:
                    intervention.delivery_status = "unknown"
                    intervention.provider_correlation_id = provider_corr
                    intervention.updated_at = finish_now
                    intervention.delivery_detail = {
                        "reconciliation_required": True,
                        "safe_reason": failure_code,
                    }
                _record_attempt(
                    session,
                    target=target,
                    attempt_number=target.attempt_count,
                    phase="timeout_unknown",
                    worker_lease_id=lease_id,
                    provider_correlation_id=provider_corr,
                    failure_code=failure_code,
                    safe_detail={"reconciliation_required": True},
                    correlation_id=command.correlation_id,
                    now=finish_now,
                )
                if case is not None:
                    _append_case_event(
                        session,
                        case=case,
                        event_type="intervention_delivery_unknown",
                        from_status=case.status,
                        to_status=case.status,
                        actor_id=str(command.created_by),
                        reason="Outreach delivery outcome unknown after adapter timeout; held for reconciliation.",
                        event_data={
                            "command_id": str(command.id),
                            "intervention_id": str(intervention.id) if intervention else None,
                            "provider_correlation_id": provider_corr,
                        },
                        now=finish_now,
                    )
            else:
                target.execution_status = "failed"
                target.failure_code = failure_code
                target.executed_at = finish_now
                target.safe_detail = {"safe_reason": failure_code}
                if intervention is not None:
                    intervention.delivery_status = "failed"
                    intervention.provider_correlation_id = provider_corr
                    intervention.updated_at = finish_now
                    intervention.delivery_detail = {"safe_reason": failure_code}
                _record_attempt(
                    session,
                    target=target,
                    attempt_number=target.attempt_count,
                    phase="permanent_failed",
                    worker_lease_id=lease_id,
                    provider_correlation_id=provider_corr,
                    failure_code=failure_code,
                    safe_detail={"safe_reason": failure_code},
                    correlation_id=command.correlation_id,
                    now=finish_now,
                )
                if case is not None:
                    _append_case_event(
                        session,
                        case=case,
                        event_type="intervention_delivery_failed",
                        from_status=case.status,
                        to_status=case.status,
                        actor_id=str(command.created_by),
                        reason="Outreach delivery failed without completion.",
                        event_data={
                            "command_id": str(command.id),
                            "intervention_id": str(intervention.id) if intervention else None,
                            "safe_reason": failure_code,
                        },
                        now=finish_now,
                    )

            _refresh_command_status(session, command, finish_now)
            return {
                "target_id": str(target.id),
                "execution_status": target.execution_status,
                "provider_correlation_id": provider_corr,
                "failure_code": failure_code,
            }


def dispatch_p4_command_targets(
    session_factory=None,
    *,
    command_id: UUID | None = None,
    limit: int = 20,
    worker_id: str | None = None,
) -> list[dict]:
    """Expire stale leases and execute pending command targets safely."""
    session_factory = session_factory or get_session_factory()
    _expire_stale_leases(session_factory, _now())

    with session_factory() as session:
        query = (
            select(ActionCommandTarget.id)
            .where(ActionCommandTarget.execution_status == "pending")
            .order_by(ActionCommandTarget.created_at.asc(), ActionCommandTarget.id.asc())
            .limit(limit)
        )
        if command_id is not None:
            query = query.where(ActionCommandTarget.command_id == command_id)
        target_ids = session.scalars(query).all()

    return [
        execute_single_target(tid, session_factory=session_factory, worker_id=worker_id)
        for tid in target_ids
    ]


def reconcile_command_target(
    session: Session,
    *,
    access,
    actor_id: UUID,
    institution_id: UUID,
    command_id: UUID,
    target_id: UUID,
    mode: str,
    resolution: str | None,
    note: str,
    correlation_id: UUID,
) -> dict:
    """Resolve an unknown_delivery target from provider evidence or operator decision."""
    if mode not in {"query_provider", "operator_decision"}:
        raise ValueError("Reconciliation mode must be 'query_provider' or 'operator_decision'.")
    if not isinstance(note, str) or not note.strip():
        raise ValueError("Reconciliation note is required.")

    command = session.scalar(
        select(ActionCommand)
        .where(
            ActionCommand.id == command_id,
            ActionCommand.institution_id == institution_id,
        )
        .with_for_update()
    )
    if command is None:
        raise LookupError("Command not found.")

    target = session.scalar(
        select(ActionCommandTarget)
        .where(
            ActionCommandTarget.id == target_id,
            ActionCommandTarget.command_id == command_id,
            ActionCommandTarget.institution_id == institution_id,
        )
        .with_for_update()
    )
    if target is None:
        raise LookupError("Command target not found.")

    enrollment = session.scalar(
        select(Enrollment).where(
            Enrollment.id == target.enrollment_id,
            Enrollment.institution_id == institution_id,
            Enrollment.program_id == target.program_id,
        )
    )
    case = (
        session.scalar(
            select(SupportCase)
            .where(SupportCase.id == target.case_id)
            .with_for_update()
        )
        if target.case_id else None
    )
    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=target.program_id,
        cohort_id=enrollment.cohort_id if enrollment else None,
        team_id=case.team_id if case else target.target_team_id,
        required_roles={"technical_operator", "academic_operations_manager", "counselor"},
    ):
        raise PermissionError("Reconciliation permission is not available.")

    if target.execution_status != "unknown_delivery":
        raise ValueError("Only targets in unknown_delivery state require reconciliation.")

    final_outcome = resolution
    provider_corr = target.provider_correlation_id
    if mode == "query_provider":
        outreach = resolve_active_outreach_configuration(
            session,
            institution_id=institution_id,
            program_id=target.program_id,
            configuration_id=command.outreach_config_id,
        )
        if outreach is None:
            raise ValueError("Outreach configuration is unavailable for provider reconciliation.")
        provider_state = reconcile_outreach_channel(
            provider_idempotency_key=target.provider_idempotency_key,
            provider_correlation_id=target.provider_correlation_id,
            adapter=outreach["content"]["adapter"],
            credential=outreach["credential"],
            endpoint=outreach["content"].get("endpoint"),
        )
        provider_corr = provider_state.get("provider_correlation_id") or provider_corr
        status_val = provider_state.get("status")
        if status_val == "unknown":
            raise ValueError("Provider status remains unknown; provide explicit operator reconciliation.")
        final_outcome = status_val

    if final_outcome not in {"confirmed", "failed", "cancelled"}:
        raise ValueError("Final reconciliation resolution must be confirmed, failed, or cancelled.")

    now = _now()
    target.execution_status = final_outcome
    target.provider_correlation_id = provider_corr
    target.failure_code = None if final_outcome == "confirmed" else (target.failure_code or f"reconciled_{final_outcome}")
    target.reconciled_by = actor_id
    target.reconciled_at = now
    target.reconciliation_note = note.strip()[:300]
    target.safe_detail = {**(target.safe_detail or {}), "reconciliation_outcome": final_outcome}
    target.executed_at = now
    target.updated_at = now

    if target.intervention_id is not None:
        intervention = session.scalar(
            select(Intervention)
            .where(Intervention.id == target.intervention_id)
            .with_for_update()
        )
        if intervention is not None:
            intervention.delivery_status = "delivered" if final_outcome == "confirmed" else final_outcome
            intervention.provider_correlation_id = provider_corr
            if final_outcome == "confirmed":
                intervention.delivered_at = now
            intervention.delivery_detail = {
                "reconciled": True,
                "resolution": final_outcome,
            }
            intervention.updated_at = now

    _record_attempt(
        session,
        target=target,
        attempt_number=target.attempt_count,
        phase="reconciled",
        worker_lease_id=None,
        provider_correlation_id=provider_corr,
        failure_code=target.failure_code,
        safe_detail={"mode": mode, "resolution": final_outcome},
        correlation_id=correlation_id,
        now=now,
    )

    if case is not None:
        _append_case_event(
            session,
            case=case,
            event_type="intervention_reconciled",
            from_status=case.status,
            to_status=case.status,
            actor_id=str(actor_id),
            reason=f"Unknown delivery reconciled as {final_outcome}.",
            event_data={
                "command_id": str(command.id),
                "target_id": str(target.id),
                "resolution": final_outcome,
                "provider_correlation_id": provider_corr,
            },
            now=now,
        )

    _refresh_command_status(session, command, now)
    session.flush()
    return command_summary_json(session, command)

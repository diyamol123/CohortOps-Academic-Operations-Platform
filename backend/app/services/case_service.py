"""Transactional support-case lifecycle and durable event history."""

from contextlib import nullcontext
from datetime import datetime, timezone
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.p3_trigger_outbox import P3TriggerOutbox


class CaseError(Exception):
    """Base error for support-case operations."""


class CaseNotFound(CaseError):
    pass


class CaseRevisionConflict(CaseError):
    pass


class InvalidCaseTransition(CaseError):
    pass


class ActiveCaseConflict(CaseError):
    pass


class CaseValidationError(CaseError):
    pass


def _require_fresh_session(session: Session) -> None:
    """Retained for compatibility; operations may join an outer transaction."""


def _transaction(session: Session):
    """Join the caller's transaction, or create one when called independently."""
    return nullcontext() if session.in_transaction() else session.begin()


def _now():
    return datetime.now(timezone.utc)


def _add_case_preparation_outbox(session, case, event):
    session.add(
        P3TriggerOutbox(
            institution_id=case.institution_id,
            program_id=case.program_id,
            case_id=case.id,
            source_event_id=event.id,
            trigger_revision=event.revision,
            capability="learner_case_preparation",
            status="deferred",
            defer_reason="provider_approval_required",
        )
    )
    session.flush()



def record_case_evidence_update(
    session: Session,
    *,
    institution_id: UUID,
    program_id: UUID,
    enrollment_id: UUID,
    learning_event_revision_ids: list[UUID],
    actor_id: str = "connector-evidence-worker",
    correlation_id: UUID | None = None,
) -> int:
    """Append one auditable evidence update per active case and enqueue P3.

    Revision IDs are sorted and incorporated into a deterministic event ID.
    Replaying the same evidence batch therefore cannot create another event
    or outbox record for the same case.
    """
    revision_ids = sorted(
        {UUID(str(value)) for value in learning_event_revision_ids},
        key=str,
    )
    if not revision_ids:
        return 0

    created = 0
    with _transaction(session):
        cases = session.execute(
            select(SupportCase)
            .where(
                SupportCase.institution_id == institution_id,
                SupportCase.program_id == program_id,
                SupportCase.enrollment_id == enrollment_id,
                SupportCase.status != "resolved",
            )
            .order_by(SupportCase.id)
            .with_for_update()
        ).scalars().all()

        revision_key = ",".join(str(value) for value in revision_ids)

        for case in cases:
            event_id = uuid5(
                NAMESPACE_URL,
                f"cohortops:evidence-update:{case.id}:{revision_key}",
            )

            # Check after locking the case so concurrent replays serialize.
            existing = session.scalar(
                select(CaseEvent.id).where(CaseEvent.id == event_id)
            )
            if existing is not None:
                continue

            case.revision += 1
            event = CaseEvent(
                id=event_id,
                institution_id=case.institution_id,
                program_id=case.program_id,
                case_id=case.id,
                revision=case.revision,
                event_type="evidence_updated",
                from_status=case.status,
                to_status=case.status,
                actor_id=actor_id,
                reason="Material learning evidence updated by connector refresh.",
                event_data={
                    "learning_event_revision_ids": [
                        str(value) for value in revision_ids
                    ],
                    "source_event_count": len(revision_ids),
                    "correlation_id": (
                        str(correlation_id) if correlation_id else None
                    ),
                },
            )
            session.add(event)
            session.flush()
            _add_case_preparation_outbox(session, case, event)
            created += 1

    return created


def _case_query(case_id, institution_id, program_id):
    return select(SupportCase).where(
        SupportCase.id == case_id,
        SupportCase.institution_id == institution_id,
        SupportCase.program_id == program_id,
    )


def create_support_case(
    session: Session,
    *,
    institution_id: UUID,
    program_id: UUID,
    enrollment_id: UUID,
    concern: str,
    actor_id: str | None = None,
    due_at: datetime | None = None,
    correlation_id: UUID | None = None,
):
    """Create a new case and its initial event atomically."""
    _require_fresh_session(session)

    concern = concern.strip()
    if not concern or len(concern) > 200:
        raise CaseValidationError("Concern must contain 1–200 characters.")

    if due_at is not None and due_at.tzinfo is None:
        raise CaseValidationError("due_at must be timezone-aware.")

    case_id = uuid4()

    try:
        with _transaction(session):
            case = SupportCase(
                id=case_id,
                institution_id=institution_id,
                program_id=program_id,
                enrollment_id=enrollment_id,
                concern=concern,
                status="new",
                revision=1,
                due_at=due_at,
            )
            session.add(case)
            session.flush()

            case_event = CaseEvent(
                id=uuid4(),
                institution_id=institution_id,
                program_id=program_id,
                case_id=case_id,
                revision=1,
                event_type="case_created",
                from_status=None,
                to_status="new",
                actor_id=actor_id,
                event_data=(
                    {"correlation_id": str(correlation_id)}
                    if correlation_id else {}
                ),
                occurred_at=_now(),
            )
            session.add(case_event)
            session.flush()


        return case

    except IntegrityError as exc:
        message = str(exc.orig).lower()
        if "uq_active_support_case_enrollment_concern" in message:
            raise ActiveCaseConflict(
                "An active case already exists for this enrollment and concern."
            ) from exc
        raise


def apply_case_action(
    session: Session,
    *,
    case_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    expected_revision: int,
    action: str,
    actor_id: str | None = None,
    team_id: str | None = None,
    assignee_id: str | None = None,
    reason: str | None = None,
    disposition: str | None = None,
    correlation_id: UUID | None = None,
):
    """Apply one valid case transition and append its event atomically."""
    _require_fresh_session(session)

    if expected_revision < 1:
        raise CaseValidationError("expected_revision must be positive.")

    if action not in {"assign", "start", "resolve", "reopen"}:
        raise CaseValidationError(
            "Supported actions are assign, start, resolve and reopen. "
            "Use create_follow_up to schedule follow-up work."
        )

    with _transaction(session):
        case = session.execute(
            _case_query(case_id, institution_id, program_id).with_for_update()
        ).scalar_one_or_none()

        if case is None:
            raise CaseNotFound("Case not found in the requested scope.")

        if case.revision != expected_revision:
            raise CaseRevisionConflict(
                f"Expected revision {expected_revision}; "
                f"current revision is {case.revision}."
            )

        old_status = case.status
        event_data = {}
        if correlation_id is not None:
            event_data["correlation_id"] = str(correlation_id)

        if action == "assign":
            if old_status != "new":
                raise InvalidCaseTransition("Only new cases can be assigned.")
            if not team_id and not assignee_id:
                raise CaseValidationError(
                    "Provide a team_id or an assignee_id."
                )
            case.team_id = team_id
            case.assignee_id = assignee_id
            case.status = "assigned"

        elif action == "start":
            if old_status != "assigned":
                raise InvalidCaseTransition(
                    "Only assigned cases can be started."
                )
            case.status = "in_progress"

        elif action == "resolve":
            if old_status not in {
                "assigned", "in_progress", "awaiting_follow_up"
            }:
                raise InvalidCaseTransition(
                    "This case cannot be resolved from its current status."
                )
            if not disposition or not disposition.strip():
                raise CaseValidationError(
                    "A resolution disposition is required."
                )
            case.status = "resolved"
            case.disposition = disposition.strip()
            case.resolved_at = _now()
            event_data["disposition"] = case.disposition

        elif action == "reopen":
            if old_status != "resolved":
                raise InvalidCaseTransition(
                    "Only resolved cases can be reopened."
                )
            if not reason or not reason.strip():
                raise CaseValidationError(
                    "A reason is required to reopen a case."
                )
            case.status = "new"
            case.disposition = None
            case.resolved_at = None
            event_data["reopen_reason"] = reason.strip()

        case.revision += 1
        case.updated_at = _now()

        case_event = CaseEvent(
            id=uuid4(),
            institution_id=institution_id,
            program_id=program_id,
            case_id=case.id,
            revision=case.revision,
            event_type=action,
            from_status=old_status,
            to_status=case.status,
            actor_id=actor_id,
            reason=reason,
            event_data=event_data,
            occurred_at=_now(),
        )
        session.add(case_event)
        session.flush()

        if action == "assign":
            _add_case_preparation_outbox(session, case, case_event)

    return case


def create_follow_up(
    session: Session,
    *,
    case_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    expected_revision: int,
    title: str,
    actor_id: str | None = None,
    owner_id: str | None = None,
    due_at: datetime | None = None,
    correlation_id: UUID | None = None,
):
    """Create an independent follow-up and move its case to awaiting_follow_up."""
    _require_fresh_session(session)

    title = title.strip()
    if not title or len(title) > 200:
        raise CaseValidationError("Follow-up title must contain 1–200 characters.")

    if due_at is not None and due_at.tzinfo is None:
        raise CaseValidationError("due_at must be timezone-aware.")

    follow_up_id = uuid4()

    with _transaction(session):
        case = session.execute(
            _case_query(case_id, institution_id, program_id).with_for_update()
        ).scalar_one_or_none()

        if case is None:
            raise CaseNotFound("Case not found in the requested scope.")

        if case.revision != expected_revision:
            raise CaseRevisionConflict(
                f"Expected revision {expected_revision}; "
                f"current revision is {case.revision}."
            )

        if case.status not in {"assigned", "in_progress"}:
            raise InvalidCaseTransition(
                "Follow-up can only be scheduled for assigned or in-progress cases."
            )

        old_status = case.status
        follow_up = FollowUp(
            id=follow_up_id,
            institution_id=institution_id,
            program_id=program_id,
            case_id=case.id,
            title=title,
            status="open",
            owner_id=owner_id,
            due_at=due_at,
            revision=1,
        )
        session.add(follow_up)

        case.status = "awaiting_follow_up"
        case.revision += 1
        case.updated_at = _now()

        case_event = CaseEvent(
            id=uuid4(),
            institution_id=institution_id,
            program_id=program_id,
            case_id=case.id,
            revision=case.revision,
            event_type="follow_up_scheduled",
            from_status=old_status,
            to_status="awaiting_follow_up",
            actor_id=actor_id,
            event_data={
                "follow_up_id": str(follow_up_id),
                **(
                    {"correlation_id": str(correlation_id)}
                    if correlation_id else {}
                ),
            },
            occurred_at=_now(),
        )
        session.add(case_event)
        session.flush()
        _add_case_preparation_outbox(session, case, case_event)

    return follow_up


def update_follow_up(
    session: Session,
    *,
    follow_up_id: UUID,
    institution_id: UUID,
    program_id: UUID,
    expected_revision: int,
    status: str,
    owner_id: str | None = None,
    due_at: datetime | None = None,
):
    """Update follow-up status, owner or due date independently."""
    _require_fresh_session(session)

    if status not in {"open", "in_progress", "completed", "cancelled"}:
        raise CaseValidationError("Invalid follow-up status.")

    if due_at is not None and due_at.tzinfo is None:
        raise CaseValidationError("due_at must be timezone-aware.")

    with _transaction(session):
        follow_up = session.execute(
            select(FollowUp)
            .where(
                FollowUp.id == follow_up_id,
                FollowUp.institution_id == institution_id,
                FollowUp.program_id == program_id,
            )
            .with_for_update()
        ).scalar_one_or_none()

        if follow_up is None:
            raise CaseNotFound("Follow-up not found in the requested scope.")

        if follow_up.revision != expected_revision:
            raise CaseRevisionConflict(
                f"Expected revision {expected_revision}; "
                f"current revision is {follow_up.revision}."
            )

        if follow_up.status in {"completed", "cancelled"}:
            raise InvalidCaseTransition(
                "Completed or cancelled follow-ups cannot be changed."
            )

        follow_up.status = status
        follow_up.owner_id = owner_id
        follow_up.due_at = due_at
        follow_up.completed_at = _now() if status == "completed" else None
        follow_up.revision += 1
        follow_up.updated_at = _now()
        session.flush()

    return follow_up

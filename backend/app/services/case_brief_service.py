"""Deterministic, evidence-linked P3 learner case brief preparation."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.learning_events import LearningEvent, LearningEventRevision
from backend.app.workers.p3_read_tools import extract_learning_event_revision_ids


ALLOWED_BRIEF_TRIGGER_TYPES = {
    "assign",
    "evidence_updated",
    "follow_up_scheduled",
}


class CaseBriefError(Exception):
    """Base error for CaseBrief preparation."""


class CaseBriefNotFound(CaseBriefError):
    """The requested run, case, or trigger does not exist in scope."""


class CaseBriefConflict(CaseBriefError):
    """The run or case revision is not eligible for brief preparation."""


def prepare_case_brief(
    session: Session,
    *,
    agent_run_id: UUID,
    institution_id: UUID,
    program_id: UUID,
) -> CaseBrief:
    """Create or return one deterministic brief for an exact learner case run.

    This function does not invoke an AI provider or consume workload quota.
    The caller controls transaction commit and rollback.
    """

    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == agent_run_id,
            AgentRun.institution_id == institution_id,
            AgentRun.program_id == program_id,
        )
    )

    if run is None:
        raise CaseBriefNotFound("Agent run not found.")

    if run.capability != "learner_case_preparation" or run.case_id is None:
        raise CaseBriefConflict("Run is not a learner case preparation run.")

    # A previously created immutable brief remains retrievable for its
    # original run even if the live case has since advanced.
    existing = session.scalar(
        select(CaseBrief).where(CaseBrief.agent_run_id == run.id)
    )
    if existing is not None:
        if (
            existing.institution_id != institution_id
            or existing.program_id != program_id
            or existing.case_id != run.case_id
            or existing.case_revision != run.trigger_revision
        ):
            raise CaseBriefConflict("Existing brief scope does not match the run.")
        return existing

    # Enqueueing alone is not execution. Only terminal, eligible runs
    # can produce a deterministic brief.
    if run.status not in {"fallback", "validated"}:
        raise CaseBriefConflict("Agent run is not ready for brief preparation.")

    provider_result = None
    if run.status == "validated":
        provider_result = session.scalar(
            select(AgentRunResult).where(
                AgentRunResult.agent_run_id == run.id,
                AgentRunResult.institution_id == institution_id,
            )
        )
        if provider_result is None:
            raise CaseBriefConflict(
                "Validated agent run has no persisted provider result."
            )

    try:
        trigger_id = UUID(run.trigger_reference)
    except (TypeError, ValueError) as exc:
        raise CaseBriefConflict("Agent run trigger reference is invalid.") from exc

    case = session.scalar(
        select(SupportCase).where(
            SupportCase.id == run.case_id,
            SupportCase.institution_id == institution_id,
            SupportCase.program_id == program_id,
        )
    )

    if case is None:
        raise CaseBriefNotFound("Case not found.")

    if case.revision != run.trigger_revision:
        raise CaseBriefConflict("Case revision has changed.")

    trigger_event = session.scalar(
        select(CaseEvent).where(
            CaseEvent.id == trigger_id,
            CaseEvent.institution_id == institution_id,
            CaseEvent.program_id == program_id,
            CaseEvent.case_id == case.id,
            CaseEvent.revision == run.trigger_revision,
            CaseEvent.event_type.in_(ALLOWED_BRIEF_TRIGGER_TYPES),
        )
    )

    if trigger_event is None:
        raise CaseBriefConflict("Run trigger does not match the case revision.")

    events = session.execute(
        select(CaseEvent).where(
            CaseEvent.institution_id == institution_id,
            CaseEvent.program_id == program_id,
            CaseEvent.case_id == case.id,
            CaseEvent.revision <= case.revision,
        ).order_by(CaseEvent.revision)
    ).scalars().all()

    follow_ups = session.execute(
        select(FollowUp).where(
            FollowUp.institution_id == institution_id,
            FollowUp.program_id == program_id,
            FollowUp.case_id == case.id,
        ).order_by(FollowUp.created_at, FollowUp.id)
    ).scalars().all()

    learning_rev_ids = extract_learning_event_revision_ids(events)
    learning_rows = []
    if learning_rev_ids:
        learning_rows = session.execute(
            select(LearningEventRevision, LearningEvent)
            .join(
                LearningEvent,
                (LearningEvent.id == LearningEventRevision.learning_event_id)
                & (LearningEvent.institution_id == LearningEventRevision.institution_id),
            )
            .where(
                LearningEventRevision.id.in_(learning_rev_ids),
                LearningEventRevision.institution_id == institution_id,
                LearningEvent.institution_id == institution_id,
                LearningEvent.program_id == program_id,
                LearningEvent.enrollment_id == case.enrollment_id,
            )
            .order_by(LearningEventRevision.occurred_at, LearningEventRevision.id)
        ).all()

    evidence_refs = [
        {
            "source_type": "support_case",
            "source_id": str(case.id),
            "revision": case.revision,
        }
    ]

    evidence_refs.extend(
        {
            "source_type": "case_event",
            "source_id": str(event.id),
            "revision": event.revision,
        }
        for event in events
    )

    evidence_refs.extend(
        {
            "source_type": "follow_up",
            "source_id": str(item.id),
            "revision": item.revision,
        }
        for item in follow_ups
    )

    evidence_refs.extend(
        {
            "source_type": "learning_event_revision",
            "source_id": str(rev_row.id),
            "revision": rev_row.revision,
        }
        for rev_row, _ in learning_rows
    )

    provider_executed = provider_result is not None
    generation_mode = "provider_assisted" if provider_executed else "deterministic"

    evidence_gaps = [
        "Learner notes are not available in the inspected case records.",
    ]
    if not learning_rows:
        evidence_gaps.append(
            "Milestone evidence is not available in the inspected case records."
        )

    brief_content = {
        "brief_type": "learner_case_preparation",
        "generation_mode": generation_mode,
        "provider_executed": provider_executed,
        "trigger_event_type": trigger_event.event_type,
        "case": {
            "id": str(case.id),
            "concern": case.concern,
            "status": case.status,
            "revision": case.revision,
            "disposition": case.disposition,
            "due_at": case.due_at.isoformat() if case.due_at else None,
            "created_at": case.created_at.isoformat(),
            "updated_at": case.updated_at.isoformat(),
        },
        "case_history": [
            {
                "event_id": str(event.id),
                "revision": event.revision,
                "event_type": event.event_type,
                "from_status": event.from_status,
                "to_status": event.to_status,
                "reason": event.reason,
                "occurred_at": event.occurred_at.isoformat(),
            }
            for event in events
        ],
        "follow_ups": [
            {
                "id": str(item.id),
                "title": item.title,
                "status": item.status,
                "due_at": item.due_at.isoformat() if item.due_at else None,
                "revision": item.revision,
                "completed_at": (
                    item.completed_at.isoformat()
                    if item.completed_at else None
                ),
            }
            for item in follow_ups
        ],
        "learning_evidence": [
            {
                "revision_id": str(rev_row.id),
                "learning_event_id": str(le_row.id),
                "revision": rev_row.revision,
                "kind": rev_row.kind,
                "attendance_rate": (
                    float(rev_row.attendance_rate)
                    if rev_row.attendance_rate is not None else None
                ),
                "missed_submissions": rev_row.missed_submissions,
                "occurred_at": rev_row.occurred_at.isoformat(),
            }
            for rev_row, le_row in learning_rows
        ],
        "evidence_gaps": evidence_gaps,
        "limitations": [
            "This brief summarizes recorded case information only.",
            "It does not infer learner circumstances or recommend an intervention.",
        ],
    }

    if provider_result is not None:
        brief_content["provider"] = provider_result.provider
        brief_content["deployment"] = provider_result.deployment
        brief_content["provider_explanation"] = provider_result.explanation
        brief_content["limitations"].append(
            "Provider text is explanatory only and does not authorize actions."
        )
    else:
        brief_content["limitations"].append(
            "No provider execution is represented in this deterministic brief."
        )

    # Independently resolve every evidence reference against its source
    # table, enforcing exact institution, program, case, ID and revision.
    for ref in evidence_refs:
        if not isinstance(ref, dict) or set(ref) != {
            "source_type", "source_id", "revision"
        }:
            raise CaseBriefConflict("Evidence reference structure is invalid.")

        try:
            source_id = UUID(ref["source_id"])
            revision = ref["revision"]
            if isinstance(revision, bool) or not isinstance(revision, int):
                raise ValueError("Invalid revision.")
        except (TypeError, ValueError, AttributeError) as exc:
            raise CaseBriefConflict("Evidence reference is invalid.") from exc

        source_type = ref["source_type"]

        if source_type == "support_case":
            valid = session.scalar(
                select(SupportCase.id).where(
                    SupportCase.id == source_id,
                    SupportCase.institution_id == institution_id,
                    SupportCase.program_id == program_id,
                    SupportCase.id == case.id,
                    SupportCase.revision == revision,
                )
            )
        elif source_type == "case_event":
            valid = session.scalar(
                select(CaseEvent.id).where(
                    CaseEvent.id == source_id,
                    CaseEvent.institution_id == institution_id,
                    CaseEvent.program_id == program_id,
                    CaseEvent.case_id == case.id,
                    CaseEvent.revision == revision,
                )
            )
        elif source_type == "follow_up":
            valid = session.scalar(
                select(FollowUp.id).where(
                    FollowUp.id == source_id,
                    FollowUp.institution_id == institution_id,
                    FollowUp.program_id == program_id,
                    FollowUp.case_id == case.id,
                    FollowUp.revision == revision,
                )
            )
        elif source_type == "learning_event_revision":
            valid = session.scalar(
                select(LearningEventRevision.id)
                .join(
                    LearningEvent,
                    (LearningEvent.id == LearningEventRevision.learning_event_id)
                    & (LearningEvent.institution_id == LearningEventRevision.institution_id),
                )
                .where(
                    LearningEventRevision.id == source_id,
                    LearningEventRevision.institution_id == institution_id,
                    LearningEvent.institution_id == institution_id,
                    LearningEvent.program_id == program_id,
                    LearningEvent.enrollment_id == case.enrollment_id,
                    LearningEventRevision.revision == revision,
                )
            )
        else:
            raise CaseBriefConflict("Unsupported evidence source type.")

        if valid is None:
            raise CaseBriefConflict(
                "Evidence reference does not resolve in the requested scope."
            )

    brief = CaseBrief(
        institution_id=institution_id,
        program_id=program_id,
        case_id=case.id,
        agent_run_id=run.id,
        case_revision=case.revision,
        generation_mode=generation_mode,
        brief_content=brief_content,
        evidence_refs=evidence_refs,
    )

    session.add(brief)
    session.flush()

    return brief

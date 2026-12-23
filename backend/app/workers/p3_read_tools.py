"""Scope-verified, budget-bounded read tools for P3 agent runs."""

from uuid import UUID

from sqlalchemy import func, select

from backend.app.models.academic import Cohort
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.findings import FindingMembership, FindingRevision
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.learners import Enrollment
from backend.app.models.learning_events import LearningEvent, LearningEventRevision
from backend.app.models.p5_outcomes import OutcomeWindow
from backend.app.models.signals import Signal


ALLOWED_CITATION_SOURCE_TYPES = {
    "cohort",
    "signal",
    "finding_revision",
    "support_case",
    "case_event",
    "follow_up",
    "learning_event_revision",
    "intervention",
    "outcome_observation",
    "outcome_window",
}


def _register_ref(allowed_refs: dict[str, set[tuple[str, int | None]]], source_type: str, source_id: UUID, revision: int | None):
    key = str(source_id).lower()
    allowed_refs.setdefault(key, set()).add((source_type, revision))


def extract_learning_event_revision_ids(events) -> list[UUID]:
    """Collect valid UUID learning-event revision IDs referenced in case events."""
    seen: list[UUID] = []
    seen_set: set[UUID] = set()
    for event in events:
        data = event.event_data if isinstance(event.event_data, dict) else {}
        raw_ids = data.get("learning_event_revision_ids")
        if not isinstance(raw_ids, list):
            continue
        for raw in raw_ids:
            try:
                parsed = UUID(str(raw))
            except (TypeError, ValueError, AttributeError):
                continue
            if parsed not in seen_set:
                seen_set.add(parsed)
                seen.append(parsed)
    return seen


def execute_authorized_read_tools(
    session,
    run,
    *,
    categories: set[str],
    max_tool_calls: int,
    max_context_items: int,
) -> tuple[dict, dict[str, set[tuple[str, int | None]]], list[dict]]:
    """Load minimal, scope-checked facts within data_categories and max_tool_calls."""
    allowed_refs: dict[str, set[tuple[str, int | None]]] = {}
    tool_trace: list[dict] = []
    calls_used = 0

    limitations = [
        "Only stored, scope-validated records are supplied.",
        "No missing learner circumstances are inferred.",
    ]
    if "redacted_notes" in categories:
        limitations.append("Learner notes are not stored in this repository schema.")

    facts: dict = {
        "capability": run.capability,
        "trigger_revision": run.trigger_revision,
        "evidence_limitations": limitations,
    }

    if run.capability == "cohort_investigation":
        if "cohort_metrics" not in categories:
            raise ValueError("cohort_metrics_not_allowed")
        if calls_used >= max_tool_calls:
            raise ValueError("tool_call_budget_exhausted")

        cohort = session.scalar(
            select(Cohort).where(
                Cohort.id == run.cohort_id,
                Cohort.institution_id == run.institution_id,
                Cohort.program_id == run.program_id,
                Cohort.revision == run.trigger_revision,
            )
        )
        signal = session.scalar(
            select(Signal).where(
                Signal.id == UUID(run.trigger_reference),
                Signal.institution_id == run.institution_id,
                Signal.program_id == run.program_id,
                Signal.cohort_id == run.cohort_id,
                Signal.enrollment_id.is_(None),
            )
        )
        if cohort is None or signal is None:
            raise ValueError("cohort_or_trigger_scope_changed")

        finding_revision = session.scalar(
            select(FindingRevision)
            .where(
                FindingRevision.institution_id == run.institution_id,
                FindingRevision.program_id == run.program_id,
                FindingRevision.cohort_id == run.cohort_id,
                FindingRevision.triggering_signal_id == signal.id,
            )
            .order_by(FindingRevision.revision.desc())
            .limit(1)
        )

        _register_ref(allowed_refs, "cohort", cohort.id, cohort.revision)
        _register_ref(allowed_refs, "signal", signal.id, signal.policy_revision)
        _register_ref(allowed_refs, "signal", signal.id, None)

        facts["cohort"] = {
            "id": str(cohort.id),
            "name": cohort.name,
            "revision": cohort.revision,
        }
        facts["signal"] = {
            "id": str(signal.id),
            "concern": signal.concern,
            "coverage_status": signal.coverage_status,
            "measured_at": signal.measured_at.isoformat(),
            "policy_revision": signal.policy_revision,
        }
        if finding_revision is not None:
            _register_ref(
                allowed_refs,
                "finding_revision",
                finding_revision.finding_id,
                finding_revision.revision,
            )
            facts["finding_revision"] = {
                "finding_id": str(finding_revision.finding_id),
                "revision": finding_revision.revision,
                "snapshot_at": finding_revision.snapshot_at.isoformat(),
                "evidence_links": finding_revision.evidence_links[:max_context_items],
            }

        calls_used += 1
        tool_trace.append({
            "tool": "read_cohort_metrics",
            "category": "cohort_metrics",
            "records": 2 + (1 if finding_revision is not None else 0),
        })

        if "cohort_membership" in categories and finding_revision is not None:
            if calls_used < max_tool_calls:
                member_enrollment_ids = session.scalars(
                    select(FindingMembership.enrollment_id).where(
                        FindingMembership.institution_id == run.institution_id,
                        FindingMembership.program_id == run.program_id,
                        FindingMembership.finding_id == finding_revision.finding_id,
                        FindingMembership.finding_revision == finding_revision.revision,
                    )
                ).all()
                open_case_enrollments = 0
                if member_enrollment_ids:
                    open_case_enrollments = session.scalar(
                        select(func.count(func.distinct(SupportCase.enrollment_id))).where(
                            SupportCase.institution_id == run.institution_id,
                            SupportCase.program_id == run.program_id,
                            SupportCase.enrollment_id.in_(member_enrollment_ids),
                            SupportCase.status != "resolved",
                        )
                    ) or 0
                total_members = len(member_enrollment_ids)
                facts["cohort_membership_summary"] = {
                    "finding_id": str(finding_revision.finding_id),
                    "finding_revision": finding_revision.revision,
                    "affected_enrollments": total_members,
                    "enrollments_with_open_cases": open_case_enrollments,
                    "enrollments_without_open_cases": max(0, total_members - open_case_enrollments),
                }
                calls_used += 1
                tool_trace.append({
                    "tool": "read_cohort_membership_summary",
                    "category": "cohort_membership",
                    "records": total_members,
                })
            else:
                tool_trace.append({
                    "tool": "read_cohort_membership_summary",
                    "category": "cohort_membership",
                    "skipped": "max_tool_calls_reached",
                })

    elif run.capability == "learner_case_preparation":
        if "case_history" not in categories:
            raise ValueError("case_history_not_allowed")
        if calls_used >= max_tool_calls:
            raise ValueError("tool_call_budget_exhausted")

        case = session.scalar(
            select(SupportCase).where(
                SupportCase.id == run.case_id,
                SupportCase.institution_id == run.institution_id,
                SupportCase.program_id == run.program_id,
                SupportCase.revision == run.trigger_revision,
            )
        )
        event = session.scalar(
            select(CaseEvent).where(
                CaseEvent.id == UUID(run.trigger_reference),
                CaseEvent.institution_id == run.institution_id,
                CaseEvent.program_id == run.program_id,
                CaseEvent.case_id == run.case_id,
                CaseEvent.revision == run.trigger_revision,
            )
        )
        if case is None or event is None:
            raise ValueError("case_or_trigger_scope_changed")

        events = session.scalars(
            select(CaseEvent)
            .where(
                CaseEvent.institution_id == run.institution_id,
                CaseEvent.program_id == run.program_id,
                CaseEvent.case_id == run.case_id,
                CaseEvent.revision <= run.trigger_revision,
            )
            .order_by(CaseEvent.revision.desc())
            .limit(max_context_items)
        ).all()
        events = list(reversed(events))

        _register_ref(allowed_refs, "support_case", case.id, case.revision)
        _register_ref(allowed_refs, "case_event", event.id, event.revision)
        for item in events:
            _register_ref(allowed_refs, "case_event", item.id, item.revision)

        facts["case"] = {
            "id": str(case.id),
            "concern": case.concern,
            "status": case.status,
            "revision": case.revision,
        }
        facts["trigger_event"] = {
            "id": str(event.id),
            "revision": event.revision,
            "event_type": event.event_type,
            "from_status": event.from_status,
            "to_status": event.to_status,
            "occurred_at": event.occurred_at.isoformat(),
        }
        facts["case_history"] = [
            {
                "id": str(item.id),
                "revision": item.revision,
                "event_type": item.event_type,
                "from_status": item.from_status,
                "to_status": item.to_status,
                "reason": item.reason,
                "occurred_at": item.occurred_at.isoformat(),
            }
            for item in events
        ]
        calls_used += 1
        tool_trace.append({
            "tool": "read_case_history",
            "category": "case_history",
            "records": len(events),
        })

        if "activity_timeline" in categories:
            if calls_used < max_tool_calls:
                followups = session.scalars(
                    select(FollowUp)
                    .where(
                        FollowUp.institution_id == run.institution_id,
                        FollowUp.program_id == run.program_id,
                        FollowUp.case_id == run.case_id,
                    )
                    .order_by(FollowUp.created_at.desc())
                    .limit(max_context_items)
                ).all()
                for item in followups:
                    _register_ref(allowed_refs, "follow_up", item.id, item.revision)
                facts["follow_ups"] = [
                    {
                        "id": str(item.id),
                        "title": item.title,
                        "status": item.status,
                        "revision": item.revision,
                    }
                    for item in followups
                ]

                rev_ids = extract_learning_event_revision_ids(events)[:max_context_items]
                learning_revisions = []
                if rev_ids:
                    learning_rows = session.execute(
                        select(LearningEventRevision, LearningEvent)
                        .join(
                            LearningEvent,
                            (LearningEvent.id == LearningEventRevision.learning_event_id)
                            & (LearningEvent.institution_id == LearningEventRevision.institution_id),
                        )
                        .where(
                            LearningEventRevision.id.in_(rev_ids),
                            LearningEventRevision.institution_id == run.institution_id,
                            LearningEvent.institution_id == run.institution_id,
                            LearningEvent.program_id == run.program_id,
                            LearningEvent.enrollment_id == case.enrollment_id,
                        )
                        .order_by(LearningEventRevision.occurred_at.desc())
                        .limit(max_context_items)
                    ).all()
                    for rev_row, le_row in learning_rows:
                        _register_ref(allowed_refs, "learning_event_revision", rev_row.id, rev_row.revision)
                        learning_revisions.append({
                            "id": str(rev_row.id),
                            "learning_event_id": str(le_row.id),
                            "revision": rev_row.revision,
                            "kind": rev_row.kind,
                            "attendance_rate": (
                                float(rev_row.attendance_rate)
                                if rev_row.attendance_rate is not None else None
                            ),
                            "missed_submissions": rev_row.missed_submissions,
                            "occurred_at": rev_row.occurred_at.isoformat(),
                        })
                facts["learning_evidence"] = learning_revisions
                calls_used += 1
                tool_trace.append({
                    "tool": "read_activity_timeline",
                    "category": "activity_timeline",
                    "records": len(followups) + len(learning_revisions),
                })
            else:
                tool_trace.append({
                    "tool": "read_activity_timeline",
                    "category": "activity_timeline",
                    "skipped": "max_tool_calls_reached",
                })

        if "intervention_outcomes" in categories:
            if calls_used < max_tool_calls:
                interventions = session.scalars(
                    select(Intervention)
                    .where(
                        Intervention.institution_id == run.institution_id,
                        Intervention.program_id == run.program_id,
                        Intervention.case_id == run.case_id,
                    )
                    .order_by(Intervention.created_at.desc())
                    .limit(max_context_items)
                ).all()
                for item in interventions:
                    _register_ref(allowed_refs, "intervention", item.id, None)
                intervention_ids = [item.id for item in interventions]
                observations = []
                if intervention_ids:
                    observations = session.scalars(
                        select(OutcomeObservation)
                        .where(
                            OutcomeObservation.institution_id == run.institution_id,
                            OutcomeObservation.program_id == run.program_id,
                            OutcomeObservation.intervention_id.in_(intervention_ids),
                        )
                        .order_by(OutcomeObservation.observed_at.desc())
                        .limit(max_context_items)
                    ).all()
                    for obs in observations:
                        _register_ref(allowed_refs, "outcome_observation", obs.id, None)
                facts["intervention_outcomes"] = {
                    "interventions": [
                        {
                            "id": str(item.id),
                            "intervention_type": item.intervention_type,
                            "delivery_status": item.delivery_status,
                        }
                        for item in interventions
                    ],
                    "observations": [
                        {
                            "id": str(obs.id),
                            "intervention_id": str(obs.intervention_id),
                            "observation_type": obs.observation_type,
                            "coverage_status": obs.coverage_status,
                        }
                        for obs in observations
                    ],
                }
                calls_used += 1
                tool_trace.append({
                    "tool": "read_intervention_outcomes",
                    "category": "intervention_outcomes",
                    "records": len(interventions) + len(observations),
                })
            else:
                tool_trace.append({
                    "tool": "read_intervention_outcomes",
                    "category": "intervention_outcomes",
                    "skipped": "max_tool_calls_reached",
                })
    elif run.capability == "outcome_review":
        if "intervention_outcomes" not in categories:
            raise ValueError("intervention_outcomes_not_allowed")
        if calls_used >= max_tool_calls:
            raise ValueError("tool_call_budget_exhausted")

        window = session.scalar(
            select(OutcomeWindow).where(
                OutcomeWindow.id == UUID(run.trigger_reference),
                OutcomeWindow.institution_id == run.institution_id,
                OutcomeWindow.program_id == run.program_id,
                OutcomeWindow.revision == run.trigger_revision,
            )
        )
        if window is None or window.status not in {"closed", "reviewed"}:
            raise ValueError("outcome_window_scope_changed")

        _register_ref(allowed_refs, "outcome_window", window.id, window.revision)
        _register_ref(allowed_refs, "outcome_window", window.id, None)

        obs_stmt = (
            select(OutcomeObservation, Intervention, Enrollment)
            .join(
                Intervention,
                (Intervention.id == OutcomeObservation.intervention_id)
                & (Intervention.institution_id == OutcomeObservation.institution_id)
                & (Intervention.program_id == OutcomeObservation.program_id),
            )
            .join(
                Enrollment,
                (Enrollment.id == Intervention.enrollment_id)
                & (Enrollment.institution_id == Intervention.institution_id)
                & (Enrollment.program_id == Intervention.program_id),
            )
            .where(
                OutcomeObservation.institution_id == run.institution_id,
                OutcomeObservation.program_id == run.program_id,
                OutcomeObservation.window_end >= window.window_start,
                OutcomeObservation.window_start <= window.window_end,
            )
            .order_by(OutcomeObservation.observed_at.desc())
        )
        if window.cohort_id is not None:
            obs_stmt = obs_stmt.where(Enrollment.cohort_id == window.cohort_id)

        rows = session.execute(obs_stmt).all()
        complete_rows = [
            (obs, iv, enr) for obs, iv, enr in rows if obs.coverage_status == "complete"
        ]
        inadequate_count = len(rows) - len(complete_rows)

        bounded_rows = complete_rows[:max_context_items]
        for obs, iv, _enr in bounded_rows:
            _register_ref(allowed_refs, "outcome_observation", obs.id, None)
            _register_ref(allowed_refs, "intervention", iv.id, None)

        complete_learners = len({enr.id for _obs, _iv, enr in complete_rows})
        confirmed_contacts = sum(
            1 for _obs, iv, _enr in complete_rows if iv.delivery_status == "delivered"
        )
        reengaged = sum(
            1
            for obs, _iv, _enr in complete_rows
            if (
                bool(obs.measured_value.get("reengaged"))
                if isinstance(obs.measured_value, dict) and "reengaged" in obs.measured_value
                else obs.qualifying_event_count > 0
            )
        )

        facts["outcome_window"] = {
            "id": str(window.id),
            "title": window.title,
            "program_id": str(window.program_id),
            "cohort_id": str(window.cohort_id) if window.cohort_id else None,
            "revision": window.revision,
            "window_start": window.window_start.isoformat(),
            "window_end": window.window_end.isoformat(),
        }
        facts["deterministic_outcomes"] = {
            "complete_coverage_learners": complete_learners,
            "complete_coverage_observations": len(complete_rows),
            "confirmed_contacts": confirmed_contacts,
            "observed_reengagements": reengaged,
            "inadequate_coverage_excluded": inadequate_count,
            "causal_claim_prohibited": True,
        }
        facts["sampled_observations"] = [
            {
                "observation_id": str(obs.id),
                "intervention_id": str(iv.id),
                "coverage_status": obs.coverage_status,
                "qualifying_event_count": obs.qualifying_event_count,
                "eligible_event_count": obs.eligible_event_count,
            }
            for obs, iv, _enr in bounded_rows
        ]
        calls_used += 1
        tool_trace.append({
            "tool": "read_outcome_window_summary",
            "category": "intervention_outcomes",
            "records": len(rows),
        })

        if (
            "cohort_metrics" in categories
            and window.cohort_id is not None
            and calls_used < max_tool_calls
        ):
            cohort = session.scalar(
                select(Cohort).where(
                    Cohort.id == window.cohort_id,
                    Cohort.institution_id == run.institution_id,
                    Cohort.program_id == run.program_id,
                )
            )
            if cohort is not None:
                _register_ref(allowed_refs, "cohort", cohort.id, cohort.revision)
                facts["cohort"] = {
                    "id": str(cohort.id),
                    "name": cohort.name,
                    "revision": cohort.revision,
                }
                calls_used += 1
                tool_trace.append({
                    "tool": "read_outcome_cohort_metadata",
                    "category": "cohort_metrics",
                    "records": 1,
                })
    else:
        raise ValueError("unsupported_capability")

    facts["tool_trace"] = tool_trace
    return facts, allowed_refs, tool_trace

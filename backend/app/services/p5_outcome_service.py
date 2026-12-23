"""P5 deterministic outcome intelligence, drill-down, connected trail, and CSV export."""

import csv
import io
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort, Program
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.findings import FindingMembership, FindingRevision
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.learning_events import LearningEvent, LearningEventRevision
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
)
from backend.app.models.p5_outcomes import OutcomeWindow
from backend.app.models.proposals import Proposal, ProposalApproval
from backend.app.models.signals import Signal
from backend.app.services.scope_service import EffectiveAccess, scope_allows


OUTCOME_PERMITTED_ROLES = {
    "program_owner",
    "academic_operations_manager",
    "counselor",
    "auditor",
}

OUTCOME_WINDOW_MANAGE_ROLES = {
    "program_owner",
    "academic_operations_manager",
}


class OutcomeError(Exception):
    """Base error for P5 outcome operations."""


class OutcomeValidationError(OutcomeError):
    """Invalid outcome window or filter arguments."""


class OutcomeNotFound(OutcomeError):
    """Requested outcome window or trail entity was not found in scope."""


class OutcomeConflict(OutcomeError):
    """Outcome window state or revision mismatch."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _transaction(session: Session):
    return nullcontext() if session.in_transaction() else session.begin()


def _csv_safe(value) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _serialize_window(window: OutcomeWindow) -> dict:
    return {
        "id": str(window.id),
        "institution_id": str(window.institution_id),
        "program_id": str(window.program_id),
        "cohort_id": str(window.cohort_id) if window.cohort_id else None,
        "title": window.title,
        "qualifying_activity_definition": window.qualifying_activity_definition,
        "window_start": window.window_start.isoformat(),
        "window_end": window.window_end.isoformat(),
        "status": window.status,
        "revision": window.revision,
        "closed_at": window.closed_at.isoformat() if window.closed_at else None,
        "created_at": window.created_at.isoformat(),
        "updated_at": window.updated_at.isoformat(),
    }


def create_outcome_window(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    program_id: uuid.UUID,
    cohort_id: uuid.UUID | None,
    title: str,
    qualifying_activity_definition: dict,
    window_start: datetime,
    window_end: datetime,
) -> dict:
    """Create a declared observation window for deterministic outcome reporting."""
    clean_title = title.strip()
    if not clean_title:
        raise OutcomeValidationError("Window title is required.")
    if window_end < window_start:
        raise OutcomeValidationError("window_end must be >= window_start.")

    with _transaction(session):
        prog = session.execute(
            select(Program).where(
                Program.institution_id == institution_id,
                Program.id == program_id,
                Program.status == "active",
            )
        ).scalar_one_or_none()
        if prog is None:
            raise OutcomeNotFound("Program was not found in institution scope.")

        if cohort_id is not None:
            cohort = session.execute(
                select(Cohort).where(
                    Cohort.institution_id == institution_id,
                    Cohort.program_id == program_id,
                    Cohort.id == cohort_id,
                    Cohort.status == "active",
                )
            ).scalar_one_or_none()
            if cohort is None:
                raise OutcomeNotFound("Cohort was not found in program scope.")

        window = OutcomeWindow(
            institution_id=institution_id,
            program_id=program_id,
            cohort_id=cohort_id,
            title=clean_title,
            qualifying_activity_definition=dict(
                qualifying_activity_definition or {}
            ),
            window_start=window_start,
            window_end=window_end,
            status="open",
            revision=1,
            created_by=actor_id,
        )
        session.add(window)
        session.flush()
        return _serialize_window(window)


def list_outcome_windows(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    status: str | None = None,
) -> list[dict]:
    """Return observation windows permitted for the caller's active scopes."""
    stmt = (
        select(OutcomeWindow)
        .where(OutcomeWindow.institution_id == institution_id)
        .order_by(OutcomeWindow.window_end.desc(), OutcomeWindow.created_at.desc())
    )
    if program_id:
        stmt = stmt.where(OutcomeWindow.program_id == program_id)
    if cohort_id:
        stmt = stmt.where(OutcomeWindow.cohort_id == cohort_id)
    if status:
        stmt = stmt.where(OutcomeWindow.status == status)

    rows = session.execute(stmt).scalars().all()
    items = []
    for window in rows:
        if scope_allows(
            access,
            institution_id=institution_id,
            program_id=window.program_id,
            cohort_id=window.cohort_id,
            required_roles=OUTCOME_PERMITTED_ROLES,
        ):
            items.append(_serialize_window(window))
    return items


def _resolve_active_outcome_review_config_id(
    session: Session,
    *,
    institution_id: uuid.UUID,
    program_id: uuid.UUID,
) -> uuid.UUID | None:
    """Return active published enabled model config supporting outcome_review, or None."""
    from backend.app.models.configuration import Configuration, ConfigurationRevision

    rows = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            (ConfigurationRevision.configuration_id == Configuration.id)
            & (ConfigurationRevision.institution_id == Configuration.institution_id)
            & (ConfigurationRevision.program_id == Configuration.program_id)
            & (ConfigurationRevision.revision == Configuration.published_revision),
        )
        .join(
            Program,
            (Program.id == Configuration.program_id)
            & (Program.institution_id == Configuration.institution_id),
        )
        .where(
            Configuration.institution_id == institution_id,
            Configuration.program_id == program_id,
            Configuration.kind == "model",
            Configuration.published_revision.is_not(None),
            ConfigurationRevision.status == "published",
            Program.status == "active",
        )
        .order_by(Configuration.updated_at.desc())
    ).all()

    for config, rev in rows:
        content = rev.content
        if (
            isinstance(content, dict)
            and content.get("enabled") is True
            and "outcome_review" in (content.get("allowed_capabilities") or [])
        ):
            return config.id
    return None


def _serialize_outcome_run(
    run,
    result=None,
    *,
    include_traces: bool = False,
) -> dict:
    payload = {
        "id": str(run.id),
        "capability": run.capability,
        "status": run.status,
        "queued_at": run.queued_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "trace_visible": include_traces,
    }
    if include_traces:
        payload.update(
            {
                "failure_code": run.failure_code,
                "configuration_id": (
                    str(run.configuration_id) if run.configuration_id else None
                ),
                "configuration_revision": run.configuration_revision,
            }
        )
    return payload


def close_outcome_window(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    window_id: uuid.UUID,
    expected_revision: int,
    access: EffectiveAccess | None = None,
    auto_trigger_review: bool = True,
) -> dict:
    """Close an open observation window and trigger Outcome Review automatically."""
    from backend.app.models.agent_run_results import AgentRunResult
    from backend.app.services.agent_run_service import (
        OUTCOME_REVIEW,
        enqueue_agent_run,
    )

    if expected_revision < 1:
        raise OutcomeValidationError("expected_revision must be positive.")

    with _transaction(session):
        window = session.execute(
            select(OutcomeWindow)
            .where(
                OutcomeWindow.institution_id == institution_id,
                OutcomeWindow.id == window_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if window is None:
            raise OutcomeNotFound("Outcome window was not found.")
        if window.revision != expected_revision:
            raise OutcomeConflict("Outcome window revision has changed.")
        if window.status != "open":
            raise OutcomeConflict("Only open outcome windows can be closed.")

        now = _utc_now()
        window.status = "closed"
        window.closed_at = now
        window.closed_by = actor_id
        window.revision += 1
        window.updated_at = now
        session.flush()

        serialized = _serialize_window(window)
        if auto_trigger_review:
            config_id = _resolve_active_outcome_review_config_id(
                session,
                institution_id=institution_id,
                program_id=window.program_id,
            )
            run = enqueue_agent_run(
                session,
                institution_id=institution_id,
                program_id=window.program_id,
                capability=OUTCOME_REVIEW,
                subject_id=window.id,
                expected_revision=window.revision,
                trigger_reference=str(window.id),
                configuration_id=config_id,
            )
            session.flush()
            result = session.scalar(
                select(AgentRunResult).where(
                    AgentRunResult.agent_run_id == run.id
                )
            )
            include_traces = (
                scope_allows(
                    access,
                    institution_id=institution_id,
                    program_id=window.program_id,
                    required_roles={
                        "technical_operator",
                        "configuration_administrator",
                    },
                )
                if access is not None
                else False
            )
            serialized["auto_triggered_review"] = _serialize_outcome_run(
                run,
                result,
                include_traces=include_traces,
            )

        return serialized


def _is_observed_reengagement(observation: OutcomeObservation) -> bool:
    mv = observation.measured_value if isinstance(observation.measured_value, dict) else {}
    if "reengaged" in mv:
        return bool(mv["reengaged"])
    return observation.qualifying_event_count > 0


def _is_response_recorded(observation: OutcomeObservation) -> bool:
    mv = observation.measured_value if isinstance(observation.measured_value, dict) else {}
    if "responded" in mv:
        return bool(mv["responded"])
    return False


def _load_scoped_observations_and_interventions(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    action: str | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
):
    obs_stmt = (
        select(
            OutcomeObservation,
            Intervention,
            Enrollment,
            SupportCase,
            Program,
            Cohort,
        )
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
        .join(
            Program,
            and_(
                Program.institution_id == Intervention.institution_id,
                Program.id == Intervention.program_id,
            ),
        )
        .join(
            Cohort,
            and_(
                Cohort.institution_id == Enrollment.institution_id,
                Cohort.program_id == Enrollment.program_id,
                Cohort.id == Enrollment.cohort_id,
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
        obs_stmt = obs_stmt.where(OutcomeObservation.program_id == program_id)
    if action:
        obs_stmt = obs_stmt.where(Intervention.intervention_type == action)
    if window_start:
        obs_stmt = obs_stmt.where(OutcomeObservation.window_end >= window_start)
    if window_end:
        obs_stmt = obs_stmt.where(OutcomeObservation.window_start <= window_end)

    scoped_observations = []
    for obs, iv, enrollment, case, program, cohort in session.execute(obs_stmt).all():
        if cohort_id and enrollment.cohort_id != cohort_id:
            continue
        if not scope_allows(
            access,
            institution_id=institution_id,
            program_id=obs.program_id,
            cohort_id=enrollment.cohort_id,
            team_id=case.team_id if case else None,
            required_roles=OUTCOME_PERMITTED_ROLES,
        ):
            continue
        scoped_observations.append((obs, iv, enrollment, case, program, cohort))

    iv_stmt = (
        select(Intervention, Enrollment, SupportCase, Program, Cohort)
        .join(
            Enrollment,
            and_(
                Intervention.enrollment_id == Enrollment.id,
                Intervention.institution_id == Enrollment.institution_id,
                Intervention.program_id == Enrollment.program_id,
            ),
        )
        .join(
            Program,
            and_(
                Program.institution_id == Intervention.institution_id,
                Program.id == Intervention.program_id,
            ),
        )
        .join(
            Cohort,
            and_(
                Cohort.institution_id == Enrollment.institution_id,
                Cohort.program_id == Enrollment.program_id,
                Cohort.id == Enrollment.cohort_id,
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
        .where(Intervention.institution_id == institution_id)
    )
    if program_id:
        iv_stmt = iv_stmt.where(Intervention.program_id == program_id)
    if cohort_id:
        iv_stmt = iv_stmt.where(Enrollment.cohort_id == cohort_id)
    if action:
        iv_stmt = iv_stmt.where(Intervention.intervention_type == action)

    scoped_interventions = []
    for iv, enrollment, case, program, cohort in session.execute(iv_stmt).all():
        if not scope_allows(
            access,
            institution_id=institution_id,
            program_id=iv.program_id,
            cohort_id=enrollment.cohort_id,
            team_id=case.team_id if case else None,
            required_roles=OUTCOME_PERMITTED_ROLES,
        ):
            continue
        scoped_interventions.append((iv, enrollment, case, program, cohort))

    return scoped_observations, scoped_interventions


def compute_outcome_intelligence(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    action: str | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> dict:
    """Compute backward-compatible + P5 coverage-separated outcome intelligence."""
    if window_start and window_end and window_start > window_end:
        raise OutcomeValidationError("Invalid observation window.")

    scoped_obs, scoped_ivs = _load_scoped_observations_and_interventions(
        session,
        access=access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        action=action,
        window_start=window_start,
        window_end=window_end,
    )

    grouped = {}
    program_summary: dict[str, dict] = {}

    complete_enrollment_ids: set[uuid.UUID] = set()
    complete_observations_count = 0
    observed_reengagements_count = 0
    response_count = 0
    complete_eligible_event_denom = 0
    complete_qualifying_event_count = 0
    inadequate_items = []

    for obs, iv, enrollment, case, program, cohort in scoped_obs:
        key = (
            str(obs.program_id),
            str(enrollment.cohort_id),
            iv.intervention_type,
        )
        group = grouped.setdefault(
            key,
            {
                "program_id": key[0],
                "program_name": program.name,
                "cohort_id": key[1],
                "cohort_name": cohort.name,
                "action": key[2],
                "eligible_denominator": 0,
                "qualifying_count": 0,
                "observation_count": 0,
                "coverage_gaps": 0,
                "coverage_statuses": {},
                "complete_coverage_learners": set(),
                "observed_reengagements_count": 0,
                "response_count": 0,
                "inadequate_coverage_count": 0,
                "drill_down_key": {
                    "program_id": key[0],
                    "cohort_id": key[1],
                    "action": key[2],
                },
            },
        )
        group["eligible_denominator"] += obs.eligible_event_count
        group["qualifying_count"] += obs.qualifying_event_count
        group["observation_count"] += 1
        if obs.coverage_status != "complete":
            group["coverage_gaps"] += 1
        group["coverage_statuses"][obs.coverage_status] = (
            group["coverage_statuses"].get(obs.coverage_status, 0) + 1
        )

        prog_bucket = program_summary.setdefault(
            str(program.id),
            {
                "program_id": str(program.id),
                "program_name": program.name,
                "program_code": program.code,
                "_complete_enrollments": set(),
                "_inadequate_enrollments": set(),
                "complete_coverage_learners": 0,
                "complete_coverage_observations_count": 0,
                "observed_reengagements_count": 0,
                "response_count": 0,
                "inadequate_coverage_count": 0,
                "attempted_contacts_count": 0,
                "confirmed_contacts_count": 0,
                "unknown_deliveries_count": 0,
                "failed_outreach_count": 0,
                "reach_rate": 0.0,
                "observed_reengagement_rate": 0.0,
            },
        )

        if obs.coverage_status == "complete":
            complete_observations_count += 1
            complete_enrollment_ids.add(enrollment.id)
            complete_eligible_event_denom += obs.eligible_event_count
            complete_qualifying_event_count += obs.qualifying_event_count
            group["complete_coverage_learners"].add(enrollment.id)
            prog_bucket["_complete_enrollments"].add(enrollment.id)
            prog_bucket["complete_coverage_observations_count"] += 1

            if _is_observed_reengagement(obs):
                observed_reengagements_count += 1
                group["observed_reengagements_count"] += 1
                prog_bucket["observed_reengagements_count"] += 1

            if _is_response_recorded(obs):
                response_count += 1
                group["response_count"] += 1
                prog_bucket["response_count"] += 1
        else:
            group["inadequate_coverage_count"] += 1
            prog_bucket["inadequate_coverage_count"] += 1
            prog_bucket["_inadequate_enrollments"].add(enrollment.id)
            inadequate_items.append(
                {
                    "observation_id": str(obs.id),
                    "intervention_id": str(iv.id),
                    "case_id": str(iv.case_id) if iv.case_id else None,
                    "enrollment_id": str(iv.enrollment_id),
                    "program_id": str(obs.program_id),
                    "program_name": program.name,
                    "cohort_id": str(enrollment.cohort_id),
                    "cohort_name": cohort.name,
                    "coverage_status": obs.coverage_status,
                    "eligible_event_count": obs.eligible_event_count,
                    "qualifying_event_count": obs.qualifying_event_count,
                    "exclusion_reason": (
                        f"coverage_status='{obs.coverage_status}' excluded from complete-coverage denominator"
                    ),
                }
            )

    unknown_deliveries = []
    confirmed_outreach_count = 0
    in_flight_outreach_count = 0
    pending_or_queued_outreach_count = 0
    cancelled_outreach_count = 0
    failed_outreach_count = 0
    attempted_contacts_count = len(scoped_ivs)

    for iv, enrollment, case, program, cohort in scoped_ivs:
        prog_bucket = program_summary.setdefault(
            str(program.id),
            {
                "program_id": str(program.id),
                "program_name": program.name,
                "program_code": program.code,
                "_complete_enrollments": set(),
                "_inadequate_enrollments": set(),
                "complete_coverage_learners": 0,
                "complete_coverage_observations_count": 0,
                "observed_reengagements_count": 0,
                "response_count": 0,
                "inadequate_coverage_count": 0,
                "attempted_contacts_count": 0,
                "confirmed_contacts_count": 0,
                "unknown_deliveries_count": 0,
                "failed_outreach_count": 0,
                "reach_rate": 0.0,
                "observed_reengagement_rate": 0.0,
            },
        )
        prog_bucket["attempted_contacts_count"] += 1

        if iv.delivery_status == "unknown":
            prog_bucket["unknown_deliveries_count"] += 1
            unknown_deliveries.append(
                {
                    "intervention_id": str(iv.id),
                    "case_id": str(iv.case_id) if iv.case_id else None,
                    "enrollment_id": str(iv.enrollment_id),
                    "program_id": str(iv.program_id),
                    "cohort_id": str(enrollment.cohort_id),
                    "intervention_type": iv.intervention_type,
                    "delivery_status": iv.delivery_status,
                    "provider_correlation_id": iv.provider_correlation_id,
                    "updated_at": iv.updated_at.isoformat(),
                }
            )
        elif iv.delivery_status == "delivered":
            confirmed_outreach_count += 1
            prog_bucket["confirmed_contacts_count"] += 1
        elif iv.delivery_status == "in_flight":
            in_flight_outreach_count += 1
        elif iv.delivery_status in ("pending", "queued", "sent"):
            pending_or_queued_outreach_count += 1
        elif iv.delivery_status == "cancelled":
            cancelled_outreach_count += 1
        elif iv.delivery_status == "failed":
            failed_outreach_count += 1
            prog_bucket["failed_outreach_count"] += 1

    results = []
    for item in grouped.values():
        learners_count = len(item.pop("complete_coverage_learners"))
        item["complete_coverage_learners"] = learners_count
        item["observed_reengagement_rate"] = (
            round(item["observed_reengagements_count"] / learners_count, 4)
            if learners_count > 0
            else 0.0
        )
        results.append(item)

    cross_program_summary = []
    for bucket in sorted(program_summary.values(), key=lambda x: x["program_name"]):
        complete_learners = len(bucket.pop("_complete_enrollments"))
        inadequate_learners = len(bucket.pop("_inadequate_enrollments"))
        bucket["complete_coverage_learners"] = complete_learners
        bucket["inadequate_coverage_learners_excluded"] = inadequate_learners
        bucket["reach_rate"] = (
            round(bucket["confirmed_contacts_count"] / complete_learners, 4)
            if complete_learners > 0
            else 0.0
        )
        bucket["observed_reengagement_rate"] = (
            round(bucket["observed_reengagements_count"] / complete_learners, 4)
            if complete_learners > 0
            else 0.0
        )
        cross_program_summary.append(bucket)

    complete_learners_total = len(complete_enrollment_ids)
    reach_rate = (
        round(confirmed_outreach_count / complete_learners_total, 4)
        if complete_learners_total > 0
        else 0.0
    )
    observed_reengagement_rate = (
        round(observed_reengagements_count / complete_learners_total, 4)
        if complete_learners_total > 0
        else 0.0
    )

    windows = list_outcome_windows(
        session,
        access=access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
    )

    return {
        "filters": {
            "institution_id": str(institution_id),
            "program_id": str(program_id) if program_id else None,
            "cohort_id": str(cohort_id) if cohort_id else None,
            "action": action,
            "window_start": window_start.isoformat() if window_start else None,
            "window_end": window_end.isoformat() if window_end else None,
        },
        # Backward-compatible P1-P4 aggregate keys
        "eligible_denominator": sum(x["eligible_denominator"] for x in results),
        "qualifying_count": sum(x["qualifying_count"] for x in results),
        "coverage_gaps": sum(x["coverage_gaps"] for x in results),
        "measured_count": sum(x["observation_count"] for x in results),
        "unknown_deliveries_count": len(unknown_deliveries),
        "confirmed_outreach_count": confirmed_outreach_count,
        "in_flight_outreach_count": in_flight_outreach_count,
        "failed_outreach_count": failed_outreach_count,
        "unknown_deliveries": unknown_deliveries,
        "results": results,
        "scope_rechecked": True,
        # P5 declared denominator, separated funnel & coverage exclusion intelligence
        "attempted_contacts_count": attempted_contacts_count,
        "confirmed_contacts_count": confirmed_outreach_count,
        "pending_or_queued_outreach_count": pending_or_queued_outreach_count,
        "cancelled_outreach_count": cancelled_outreach_count,
        "response_count": response_count,
        "complete_coverage_learners": complete_learners_total,
        "complete_coverage_observations_count": complete_observations_count,
        "complete_coverage_eligible_event_denominator": complete_eligible_event_denom,
        "complete_coverage_qualifying_event_count": complete_qualifying_event_count,
        "observed_reengagements_count": observed_reengagements_count,
        "reach_rate": reach_rate,
        "observed_reengagement_rate": observed_reengagement_rate,
        "inadequate_coverage_count": len(inadequate_items),
        "inadequate_coverage_excluded": True,
        "inadequate_coverage_items": inadequate_items,
        "cross_program_summary": cross_program_summary,
        "observation_windows": windows,
        "declared_denominator_rule": (
            "Only coverage_status='complete' observations enter the complete-coverage "
            "denominator and rates; partial, incomplete, and unknown coverage rows are excluded."
        ),
        "causal_claim_prohibited": True,
    }


def get_outcome_drilldown(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    action: str | None = None,
    include_inadequate: bool = True,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> dict:
    """Return scoped evidence drill-down rows for outcomes and exports."""
    if window_start and window_end and window_start > window_end:
        raise OutcomeValidationError("Invalid observation window.")

    scoped_obs, _ = _load_scoped_observations_and_interventions(
        session,
        access=access,
        institution_id=institution_id,
        program_id=program_id,
        cohort_id=cohort_id,
        action=action,
        window_start=window_start,
        window_end=window_end,
    )

    items = []
    for obs, iv, enrollment, case, program, cohort in scoped_obs:
        is_complete = obs.coverage_status == "complete"
        if not include_inadequate and not is_complete:
            continue
        items.append(
            {
                "observation_id": str(obs.id),
                "intervention_id": str(iv.id),
                "case_id": str(iv.case_id) if iv.case_id else None,
                "enrollment_id": str(iv.enrollment_id),
                "program_id": str(obs.program_id),
                "program_name": program.name,
                "cohort_id": str(enrollment.cohort_id),
                "cohort_name": cohort.name,
                "team_id": case.team_id if case else None,
                "intervention_type": iv.intervention_type,
                "delivery_status": iv.delivery_status,
                "observation_type": obs.observation_type,
                "coverage_status": obs.coverage_status,
                "included_in_complete_denominator": is_complete,
                "exclusion_reason": (
                    None
                    if is_complete
                    else f"Excluded: coverage_status={obs.coverage_status}"
                ),
                "eligible_event_count": obs.eligible_event_count,
                "qualifying_event_count": obs.qualifying_event_count,
                "observed_reengagement": (
                    _is_observed_reengagement(obs) if is_complete else False
                ),
                "responded": _is_response_recorded(obs) if is_complete else False,
                "window_start": obs.window_start.isoformat(),
                "window_end": obs.window_end.isoformat(),
                "observed_at": obs.observed_at.isoformat(),
                "evidence": obs.evidence,
            }
        )

    items.sort(key=lambda r: (r["program_name"], r["cohort_name"], r["observed_at"]))
    return {
        "count": len(items),
        "scope_rechecked": True,
        "items": items,
    }


def export_scoped_outcomes_csv(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    program_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    action: str | None = None,
    include_inadequate: bool = True,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> tuple[str, int, list[str]]:
    """Build CSV export constrained strictly to current authorized scope with formula neutralization."""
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

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "observation_id",
            "program_id",
            "program_name",
            "cohort_id",
            "cohort_name",
            "case_id",
            "enrollment_id",
            "intervention_id",
            "intervention_type",
            "delivery_status",
            "observation_type",
            "coverage_status",
            "included_in_complete_denominator",
            "observed_reengagement",
            "responded",
            "eligible_event_count",
            "qualifying_event_count",
            "window_start",
            "window_end",
        ]
    )
    scoped_program_ids: list[str] = []
    seen_programs: set[str] = set()
    for row in drilldown["items"]:
        pid = row["program_id"]
        if pid not in seen_programs:
            seen_programs.add(pid)
            scoped_program_ids.append(pid)
        writer.writerow(
            [
                _csv_safe(row["observation_id"]),
                _csv_safe(row["program_id"]),
                _csv_safe(row["program_name"]),
                _csv_safe(row["cohort_id"]),
                _csv_safe(row["cohort_name"]),
                _csv_safe(row["case_id"] or ""),
                _csv_safe(row["enrollment_id"]),
                _csv_safe(row["intervention_id"]),
                _csv_safe(row["intervention_type"]),
                _csv_safe(row["delivery_status"]),
                _csv_safe(row["observation_type"]),
                _csv_safe(row["coverage_status"]),
                _csv_safe(str(row["included_in_complete_denominator"]).lower()),
                _csv_safe(str(row["observed_reengagement"]).lower()),
                _csv_safe(str(row["responded"]).lower()),
                _csv_safe(row["eligible_event_count"]),
                _csv_safe(row["qualifying_event_count"]),
                _csv_safe(row["window_start"]),
                _csv_safe(row["window_end"]),
            ]
        )

    return output.getvalue(), len(drilldown["items"]), scoped_program_ids


def get_outcome_lifecycle_trail(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    enrollment_id: uuid.UUID | None = None,
    case_id: uuid.UUID | None = None,
    intervention_id: uuid.UUID | None = None,
) -> dict:
    """Trace FindingRevision -> Approval -> Command/Target -> Intervention -> Outcome -> LearningEvent."""
    if not any([enrollment_id, case_id, intervention_id]):
        raise OutcomeValidationError(
            "Provide at least one of enrollment_id, case_id, or intervention_id."
        )

    resolved_enrollment_id = enrollment_id
    resolved_case_id = case_id

    if intervention_id is not None:
        iv = session.execute(
            select(Intervention).where(
                Intervention.institution_id == institution_id,
                Intervention.id == intervention_id,
            )
        ).scalar_one_or_none()
        if iv is None:
            raise OutcomeNotFound("Intervention was not found.")
        resolved_enrollment_id = iv.enrollment_id
        resolved_case_id = resolved_case_id or iv.case_id

    if resolved_case_id is not None and resolved_enrollment_id is None:
        sc = session.execute(
            select(SupportCase).where(
                SupportCase.institution_id == institution_id,
                SupportCase.id == resolved_case_id,
            )
        ).scalar_one_or_none()
        if sc is None:
            raise OutcomeNotFound("Case was not found.")
        resolved_enrollment_id = sc.enrollment_id

    row = session.execute(
        select(Enrollment, Learner, Program, Cohort)
        .join(
            Learner,
            and_(
                Learner.institution_id == Enrollment.institution_id,
                Learner.id == Enrollment.learner_id,
            ),
        )
        .join(
            Program,
            and_(
                Program.institution_id == Enrollment.institution_id,
                Program.id == Enrollment.program_id,
            ),
        )
        .join(
            Cohort,
            and_(
                Cohort.institution_id == Enrollment.institution_id,
                Cohort.program_id == Enrollment.program_id,
                Cohort.id == Enrollment.cohort_id,
            ),
        )
        .where(
            Enrollment.institution_id == institution_id,
            Enrollment.id == resolved_enrollment_id,
        )
    ).first()
    if row is None:
        raise OutcomeNotFound("Enrollment was not found.")

    enrollment, learner, program, cohort = row

    case_rows = session.execute(
        select(SupportCase)
        .where(
            SupportCase.institution_id == institution_id,
            SupportCase.program_id == enrollment.program_id,
            SupportCase.enrollment_id == enrollment.id,
        )
        .order_by(SupportCase.created_at)
    ).scalars().all()
    if resolved_case_id is not None:
        case_rows = [c for c in case_rows if c.id == resolved_case_id] or case_rows

    authorized_cases = [
        c
        for c in case_rows
        if scope_allows(
            access,
            institution_id=institution_id,
            program_id=enrollment.program_id,
            cohort_id=enrollment.cohort_id,
            team_id=c.team_id,
            required_roles=OUTCOME_PERMITTED_ROLES,
        )
    ]
    if not authorized_cases and not scope_allows(
        access,
        institution_id=institution_id,
        program_id=enrollment.program_id,
        cohort_id=enrollment.cohort_id,
        team_id=None,
        required_roles=OUTCOME_PERMITTED_ROLES,
    ):
        raise OutcomeNotFound("Lifecycle trail is outside your authorized scope.")

    authorized_case_ids = [c.id for c in authorized_cases]

    finding_rows = session.execute(
        select(FindingRevision, FindingMembership)
        .join(
            FindingMembership,
            and_(
                FindingMembership.institution_id == FindingRevision.institution_id,
                FindingMembership.program_id == FindingRevision.program_id,
                FindingMembership.finding_id == FindingRevision.finding_id,
                FindingMembership.finding_revision == FindingRevision.revision,
            ),
        )
        .where(
            FindingMembership.institution_id == institution_id,
            FindingMembership.program_id == enrollment.program_id,
            FindingMembership.enrollment_id == enrollment.id,
        )
        .order_by(FindingRevision.snapshot_at, FindingRevision.revision)
    ).all()

    triggering_signal_ids = list(
        {fr.triggering_signal_id for fr, _ in finding_rows}
    )
    signal_scope_filter = (
        or_(
            Signal.enrollment_id == enrollment.id,
            Signal.id.in_(triggering_signal_ids),
        )
        if triggering_signal_ids
        else Signal.enrollment_id == enrollment.id
    )
    signals = session.execute(
        select(Signal)
        .where(
            Signal.institution_id == institution_id,
            Signal.program_id == enrollment.program_id,
            signal_scope_filter,
        )
        .order_by(Signal.measured_at)
    ).scalars().all()

    case_events = (
        session.execute(
            select(CaseEvent)
            .where(
                CaseEvent.institution_id == institution_id,
                CaseEvent.case_id.in_(authorized_case_ids),
            )
            .order_by(CaseEvent.occurred_at, CaseEvent.revision)
        )
        .scalars()
        .all()
        if authorized_case_ids
        else []
    )
    follow_ups = (
        session.execute(
            select(FollowUp)
            .where(
                FollowUp.institution_id == institution_id,
                FollowUp.case_id.in_(authorized_case_ids),
            )
            .order_by(FollowUp.created_at)
        )
        .scalars()
        .all()
        if authorized_case_ids
        else []
    )
    case_briefs = (
        session.execute(
            select(CaseBrief)
            .where(
                CaseBrief.institution_id == institution_id,
                CaseBrief.case_id.in_(authorized_case_ids),
            )
            .order_by(CaseBrief.created_at)
        )
        .scalars()
        .all()
        if authorized_case_ids
        else []
    )

    command_targets = session.execute(
        select(ActionCommandTarget)
        .where(
            ActionCommandTarget.institution_id == institution_id,
            ActionCommandTarget.program_id == enrollment.program_id,
            ActionCommandTarget.enrollment_id == enrollment.id,
        )
        .order_by(ActionCommandTarget.created_at)
    ).scalars().all()
    command_ids = list({t.command_id for t in command_targets})
    commands = (
        session.execute(
            select(ActionCommand)
            .where(ActionCommand.id.in_(command_ids))
            .order_by(ActionCommand.created_at)
        )
        .scalars()
        .all()
        if command_ids
        else []
    )
    approval_ids = list({t.approval_id for t in command_targets})
    approvals = (
        session.execute(
            select(ProposalApproval, Proposal)
            .join(
                Proposal,
                and_(
                    Proposal.institution_id == ProposalApproval.institution_id,
                    Proposal.program_id == ProposalApproval.program_id,
                    Proposal.id == ProposalApproval.proposal_id,
                ),
            )
            .where(ProposalApproval.id.in_(approval_ids))
            .order_by(ProposalApproval.approved_at)
        ).all()
        if approval_ids
        else []
    )
    target_ids = [t.id for t in command_targets]
    delivery_attempts = (
        session.execute(
            select(InterventionDeliveryAttempt)
            .where(InterventionDeliveryAttempt.command_target_id.in_(target_ids))
            .order_by(InterventionDeliveryAttempt.recorded_at)
        )
        .scalars()
        .all()
        if target_ids
        else []
    )

    interventions = session.execute(
        select(Intervention)
        .where(
            Intervention.institution_id == institution_id,
            Intervention.program_id == enrollment.program_id,
            Intervention.enrollment_id == enrollment.id,
        )
        .order_by(Intervention.created_at)
    ).scalars().all()
    iv_ids = [iv.id for iv in interventions]
    observations = (
        session.execute(
            select(OutcomeObservation)
            .where(OutcomeObservation.intervention_id.in_(iv_ids))
            .order_by(OutcomeObservation.observed_at)
        )
        .scalars()
        .all()
        if iv_ids
        else []
    )

    learning_event_rows = session.execute(
        select(LearningEventRevision, LearningEvent)
        .join(
            LearningEvent,
            and_(
                LearningEvent.institution_id == LearningEventRevision.institution_id,
                LearningEvent.id == LearningEventRevision.learning_event_id,
            ),
        )
        .where(
            LearningEvent.institution_id == institution_id,
            LearningEvent.enrollment_id == enrollment.id,
        )
        .order_by(LearningEventRevision.occurred_at, LearningEventRevision.revision)
    ).all()

    return {
        "institution_id": str(institution_id),
        "enrollment": {
            "id": str(enrollment.id),
            "learner_id": str(learner.id),
            "program_id": str(program.id),
            "program_name": program.name,
            "cohort_id": str(cohort.id),
            "cohort_name": cohort.name,
            "status": enrollment.status,
            "start_at": enrollment.start_at.isoformat(),
        },
        "findings": [
            {
                "finding_id": str(fr.finding_id),
                "revision": fr.revision,
                "scope_type": fr.scope_type,
                "triggering_signal_id": str(fr.triggering_signal_id),
                "snapshot_at": fr.snapshot_at.isoformat(),
                "evidence_links": fr.evidence_links,
            }
            for fr, _ in finding_rows
        ],
        "signals": [
            {
                "id": str(sig.id),
                "concern": sig.concern,
                "coverage_status": sig.coverage_status,
                "measured_at": sig.measured_at.isoformat(),
                "evidence_references": sig.evidence_references,
            }
            for sig in signals
        ],
        "cases": [
            {
                "id": str(c.id),
                "concern": c.concern,
                "status": c.status,
                "team_id": c.team_id,
                "assignee_id": c.assignee_id,
                "revision": c.revision,
                "created_at": c.created_at.isoformat(),
            }
            for c in authorized_cases
        ],
        "case_events": [
            {
                "id": str(ev.id),
                "case_id": str(ev.case_id),
                "revision": ev.revision,
                "event_type": ev.event_type,
                "from_status": ev.from_status,
                "to_status": ev.to_status,
                "actor_id": ev.actor_id,
                "reason": ev.reason,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in case_events
        ],
        "follow_ups": [
            {
                "id": str(fu.id),
                "case_id": str(fu.case_id),
                "title": fu.title,
                "status": fu.status,
                "due_at": fu.due_at.isoformat() if fu.due_at else None,
            }
            for fu in follow_ups
        ],
        "case_briefs": [
            {
                "id": str(cb.id),
                "case_id": str(cb.case_id),
                "agent_run_id": str(cb.agent_run_id),
                "generation_mode": cb.generation_mode,
                "brief_content": cb.brief_content,
                "evidence_refs": cb.evidence_refs,
                "created_at": cb.created_at.isoformat(),
            }
            for cb in case_briefs
        ],
        "approvals": [
            {
                "approval_id": str(app.id),
                "proposal_id": str(app.proposal_id),
                "proposal_kind": prop.kind,
                "proposal_revision": app.proposal_revision,
                "approver_id": str(app.approver_id),
                "approved_at": app.approved_at.isoformat(),
            }
            for app, prop in approvals
        ],
        "commands": [
            {
                "command_id": str(cmd.id),
                "command_type": cmd.command_type,
                "status": cmd.status,
                "playbook_key": cmd.playbook_key,
                "channel": cmd.channel,
                "created_at": cmd.created_at.isoformat(),
            }
            for cmd in commands
        ],
        "delivery_targets": [
            {
                "target_id": str(tgt.id),
                "command_id": str(tgt.command_id),
                "execution_status": tgt.execution_status,
                "attempt_count": tgt.attempt_count,
                "intervention_id": str(tgt.intervention_id) if tgt.intervention_id else None,
                "provider_correlation_id": tgt.provider_correlation_id,
                "executed_at": tgt.executed_at.isoformat() if tgt.executed_at else None,
            }
            for tgt in command_targets
        ],
        "delivery_attempts": [
            {
                "attempt_id": str(att.id),
                "attempt_number": att.attempt_number,
                "phase": att.phase,
                "failure_code": att.failure_code,
                "provider_correlation_id": att.provider_correlation_id,
                "recorded_at": att.recorded_at.isoformat(),
            }
            for att in delivery_attempts
        ],
        "interventions": [
            {
                "id": str(iv.id),
                "case_id": str(iv.case_id) if iv.case_id else None,
                "intervention_type": iv.intervention_type,
                "consent_status": iv.consent_status,
                "delivery_status": iv.delivery_status,
                "delivered_at": iv.delivered_at.isoformat() if iv.delivered_at else None,
                "created_at": iv.created_at.isoformat(),
            }
            for iv in interventions
        ],
        "outcome_observations": [
            {
                "id": str(obs.id),
                "intervention_id": str(obs.intervention_id),
                "observation_type": obs.observation_type,
                "coverage_status": obs.coverage_status,
                "included_in_complete_denominator": obs.coverage_status == "complete",
                "observed_reengagement": (
                    _is_observed_reengagement(obs)
                    if obs.coverage_status == "complete"
                    else False
                ),
                "eligible_event_count": obs.eligible_event_count,
                "qualifying_event_count": obs.qualifying_event_count,
                "window_start": obs.window_start.isoformat(),
                "window_end": obs.window_end.isoformat(),
                "observed_at": obs.observed_at.isoformat(),
                "evidence": obs.evidence,
            }
            for obs in observations
        ],
        "learning_activity": [
            {
                "revision_id": str(rev.id),
                "learning_event_id": str(rev.learning_event_id),
                "external_event_id": ev.external_event_id,
                "revision": rev.revision,
                "kind": rev.kind,
                "attendance_rate": (
                    float(rev.attendance_rate)
                    if rev.attendance_rate is not None
                    else None
                ),
                "missed_submissions": rev.missed_submissions,
                "occurred_at": rev.occurred_at.isoformat(),
            }
            for rev, ev in learning_event_rows
        ],
    }


def trigger_outcome_review(
    session: Session,
    *,
    access: EffectiveAccess,
    institution_id: uuid.UUID,
    window_id: uuid.UUID,
    configuration_id: uuid.UUID | None = None,
) -> dict:
    """Trigger bounded Outcome Review on a closed window; preserves deterministic metrics if AI disabled."""
    from backend.app.models.agent_run_results import AgentRunResult
    from backend.app.services.agent_run_service import (
        OUTCOME_REVIEW,
        enqueue_agent_run,
    )

    window = session.scalar(
        select(OutcomeWindow).where(
            OutcomeWindow.institution_id == institution_id,
            OutcomeWindow.id == window_id,
        )
    )
    if window is None:
        raise OutcomeNotFound("Outcome window was not found.")

    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=window.program_id,
        cohort_id=window.cohort_id,
        required_roles=OUTCOME_WINDOW_MANAGE_ROLES,
    ):
        raise PermissionError("Triggering Outcome Review requires authorized scope.")

    if window.status not in {"closed", "reviewed"}:
        raise OutcomeConflict(
            "Outcome window must be closed before triggering Outcome Review."
        )

    deterministic = compute_outcome_intelligence(
        session,
        access=access,
        institution_id=institution_id,
        program_id=window.program_id,
        cohort_id=window.cohort_id,
        window_start=window.window_start,
        window_end=window.window_end,
    )

    run = enqueue_agent_run(
        session,
        institution_id=institution_id,
        program_id=window.program_id,
        capability=OUTCOME_REVIEW,
        subject_id=window.id,
        expected_revision=window.revision,
        trigger_reference=str(window.id),
        configuration_id=configuration_id,
    )
    session.flush()

    result = session.scalar(
        select(AgentRunResult).where(AgentRunResult.agent_run_id == run.id)
    )

    include_traces = scope_allows(
        access,
        institution_id=institution_id,
        program_id=window.program_id,
        required_roles={"technical_operator", "configuration_administrator"},
    )

    return {
        "window": _serialize_window(window),
        "agent_run": _serialize_outcome_run(
            run,
            result,
            include_traces=include_traces,
        ),
        "ai_explanation": result.explanation if result is not None else None,
        "deterministic_metrics": deterministic,
        "metrics_preserved": True,
        "causal_claim_prohibited": True,
    }

"""Deterministic, evidence-verified cohort finding generation from P2 runs."""

from contextlib import nullcontext
from decimal import Decimal
from uuid import UUID, uuid5, NAMESPACE_URL

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort
from backend.app.models.c02_controls import ConnectorRefreshRun
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.findings import Finding, FindingMembership, FindingRevision
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.learners import Enrollment
from backend.app.models.p2_monitoring import SupportPolicyRun
from backend.app.models.signals import Signal
from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
from backend.app.services.configuration_service import _content_hash
from backend.app.services.policy_service import validate_support_policy


CONCERN = "Policy priority outreach (attendance and missed submissions)"
ID_NAMESPACE = NAMESPACE_URL


class FindingGenerationError(Exception):
    """Base error for P3 finding generation."""


class FindingGenerationNotFound(FindingGenerationError):
    """The requested policy run is not available in the supplied scope."""


class FindingGenerationEvidenceError(FindingGenerationError):
    """The policy run or its source evidence cannot be verified."""


def _transaction(session: Session):
    return nullcontext() if session.in_transaction() else session.begin()


def _uuid(value, field_name):
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{field_name} must be a valid UUID.") from exc


def _stable_id(kind, policy_run_id, cohort_id):
    return uuid5(
        ID_NAMESPACE,
        f"cohortops:p3:{kind}:{policy_run_id}:{cohort_id}",
    )


def _load_policy(session, run):
    row = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            and_(
                ConfigurationRevision.institution_id == Configuration.institution_id,
                ConfigurationRevision.program_id == Configuration.program_id,
                ConfigurationRevision.configuration_id == Configuration.id,
            ),
        )
        .where(
            Configuration.id == run.configuration_id,
            Configuration.institution_id == run.institution_id,
            Configuration.program_id == run.program_id,
            Configuration.kind == "policy",
            ConfigurationRevision.revision == run.configuration_revision,
            ConfigurationRevision.status.in_(("published", "superseded")),
        )
    ).first()

    if row is None:
        raise FindingGenerationEvidenceError(
            "The exact policy configuration revision was not found."
        )

    _, revision = row
    summary = run.result_summary

    if not isinstance(summary, dict):
        raise FindingGenerationEvidenceError("Policy run summary is invalid.")

    recorded_hash = summary.get("policy_content_hash")
    if (
        not isinstance(recorded_hash, str)
        or recorded_hash != revision.content_hash
        or _content_hash(revision.content) != revision.content_hash
    ):
        raise FindingGenerationEvidenceError(
            "The policy content hash does not match the recorded run."
        )

    try:
        policy = validate_support_policy(revision.content)
    except (TypeError, ValueError) as exc:
        raise FindingGenerationEvidenceError(
            "The historical policy revision is invalid."
        ) from exc

    return policy


def _load_source_rows(session, run, refresh, revision_ids):
    rows = session.execute(
        select(
            LearningEventRevision,
            LearningEvent,
            Enrollment,
            Connector,
        )
        .join(
            LearningEvent,
            and_(
                LearningEvent.id == LearningEventRevision.learning_event_id,
                LearningEvent.institution_id == LearningEventRevision.institution_id,
            ),
        )
        .join(
            Enrollment,
            and_(
                Enrollment.id == LearningEvent.enrollment_id,
                Enrollment.institution_id == LearningEvent.institution_id,
                Enrollment.program_id == LearningEvent.program_id,
            ),
        )
        .join(
            Connector,
            and_(
                Connector.id == LearningEvent.connector_id,
                Connector.institution_id == LearningEvent.institution_id,
            ),
        )
        .where(
            LearningEventRevision.id.in_(revision_ids),
            LearningEventRevision.institution_id == run.institution_id,
            LearningEvent.institution_id == run.institution_id,
            LearningEvent.program_id == run.program_id,
            LearningEvent.connector_id == refresh.connector_id,
            Enrollment.institution_id == run.institution_id,
            Enrollment.program_id == run.program_id,
            Connector.institution_id == run.institution_id,
            Connector.id == refresh.connector_id,
            (Connector.program_id.is_(None) | (Connector.program_id == run.program_id)),
        )
        .order_by(LearningEventRevision.id)
    ).all()

    if len(rows) != len(revision_ids):
        raise FindingGenerationEvidenceError(
            "One or more source revisions are missing or outside the run scope."
        )

    return rows


def _build_cohort_groups(rows, policy):
    attendance_limit = Decimal(
        str(policy["decision"]["priority_attendance_below"])
    )
    missed_limit = policy["decision"]["priority_missed_submissions_at_least"]

    groups = {}
    evaluated_total = 0
    affected_total = 0

    for revision, event, enrollment, connector in rows:
        if enrollment.cohort_id is None:
            raise FindingGenerationEvidenceError(
                "A source enrollment has no cohort."
            )

        cohort_id = enrollment.cohort_id
        group = groups.setdefault(
            cohort_id,
            {
                "rows": [],
                "eligible_enrollments": set(),
                "evaluated_count": 0,
                "affected_count": 0,
                "missing_count": 0,
            },
        )

        rate = revision.attendance_rate
        missed = revision.missed_submissions

        if rate is None or missed is None:
            group["missing_count"] += 1
        else:
            evaluated_total += 1
            group["evaluated_count"] += 1

            if Decimal(rate) < attendance_limit and missed >= missed_limit:
                affected_total += 1
                group["affected_count"] += 1
                group["eligible_enrollments"].add(enrollment.id)

        group["rows"].append((revision, event, enrollment))

    return groups, evaluated_total, affected_total


def _coverage_status(group):
    if group["missing_count"] == 0:
        return "complete"
    if group["evaluated_count"] == 0:
        return "incomplete"
    return "partial"


def _evidence_records(group):
    records = []

    for revision, event, enrollment in group["rows"]:
        records.append({
            "entity_type": "learning_event_revision",
            "revision_id": str(revision.id),
            "learning_event_id": str(event.id),
            "event_revision": revision.revision,
            "enrollment_id": str(enrollment.id),
            "cohort_id": str(enrollment.cohort_id),
            "occurred_at": revision.occurred_at.isoformat(),
            "attendance_rate": (
                float(revision.attendance_rate)
                if revision.attendance_rate is not None else None
            ),
            "missed_submissions": revision.missed_submissions,
            "decision_evaluable": (
                revision.attendance_rate is not None
                and revision.missed_submissions is not None
            ),
        })

    return records


def _create_cohort_finding(
    session,
    *,
    run,
    refresh,
    cohort_id,
    group,
):
    eligible_ids = sorted(
        group["eligible_enrollments"],
        key=str,
    )
    if not eligible_ids:
        return None

    cohort = session.scalar(
        select(Cohort)
        .where(
            Cohort.id == cohort_id,
            Cohort.institution_id == run.institution_id,
            Cohort.program_id == run.program_id,
        )
        .with_for_update()
    )
    if cohort is None:
        raise FindingGenerationEvidenceError(
            "The source cohort no longer exists in the policy run scope."
        )

    signal_id = _stable_id("signal", run.id, cohort_id)
    finding_id = _stable_id("finding", run.id, cohort_id)
    revision_id = _stable_id("finding-revision", run.id, cohort_id)

    evidence_records = _evidence_records(group)
    coverage = _coverage_status(group)
    watermark = refresh.source_watermark

    if watermark is not None and len(watermark) > 200:
        raise FindingGenerationEvidenceError(
            "The source watermark exceeds the Signal field limit."
        )

    signal_values = {
        "id": signal_id,
        "institution_id": run.institution_id,
        "program_id": run.program_id,
        "enrollment_id": None,
        "cohort_id": cohort_id,
        "concern": CONCERN,
        "measured_at": run.completed_at,
        "coverage_status": coverage,
        "evidence_references": evidence_records,
        "policy_revision": run.configuration_revision,
        "source_watermark": watermark,
    }

    session.execute(
        pg_insert(Signal)
        .values(**signal_values)
        .on_conflict_do_nothing(index_elements=[Signal.id])
    )

    signal = session.get(Signal, signal_id)
    if signal is None or (
        signal.institution_id != run.institution_id
        or signal.program_id != run.program_id
        or signal.cohort_id != cohort_id
        or signal.enrollment_id is not None
        or signal.policy_revision != run.configuration_revision
        or signal.evidence_references != evidence_records
        or signal.source_watermark != watermark
    ):
        raise FindingGenerationEvidenceError(
            "An existing deterministic Signal does not match this evidence."
        )

    inserted_finding_id = session.execute(
        pg_insert(Finding)
        .values(
            id=finding_id,
            institution_id=run.institution_id,
            program_id=run.program_id,
        )
        .on_conflict_do_nothing(index_elements=[Finding.id])
        .returning(Finding.id)
    ).scalar_one_or_none()
    finding_created = inserted_finding_id is not None

    finding = session.get(Finding, finding_id)
    if finding is None or (
        finding.institution_id != run.institution_id
        or finding.program_id != run.program_id
    ):
        raise FindingGenerationEvidenceError(
            "An existing deterministic Finding has an invalid scope."
        )

    evidence_links = [{
        "entity_type": "support_policy_run",
        "id": str(run.id),
        "configuration_id": str(run.configuration_id),
        "configuration_revision": run.configuration_revision,
        "policy_content_hash": run.result_summary["policy_content_hash"],
        "refresh_run_id": str(refresh.id),
        "source_watermark": watermark,
        "source_event_revision_ids": [
            record["revision_id"] for record in evidence_records
        ],
        "evaluated_event_count": group["evaluated_count"],
        "affected_event_count": group["affected_count"],
        "missing_data_count": group["missing_count"],
    }]

    session.execute(
        pg_insert(FindingRevision)
        .values(
            id=revision_id,
            institution_id=run.institution_id,
            program_id=run.program_id,
            finding_id=finding_id,
            revision=1,
            scope_type="cohort",
            cohort_id=cohort_id,
            triggering_signal_id=signal_id,
            snapshot_at=run.completed_at,
            evidence_links=evidence_links,
        )
        .on_conflict_do_nothing(index_elements=[FindingRevision.id])
    )

    finding_revision = session.get(FindingRevision, revision_id)
    if finding_revision is None or (
        finding_revision.institution_id != run.institution_id
        or finding_revision.program_id != run.program_id
        or finding_revision.finding_id != finding_id
        or finding_revision.revision != 1
        or finding_revision.scope_type != "cohort"
        or finding_revision.cohort_id != cohort_id
        or finding_revision.triggering_signal_id != signal_id
        or finding_revision.evidence_links != evidence_links
    ):
        raise FindingGenerationEvidenceError(
            "An existing FindingRevision does not match this evidence."
        )

    # Persist a deferred cohort-investigation trigger in the same transaction.
    session.execute(
        pg_insert(P3TriggerOutbox)
        .values(
            institution_id=run.institution_id,
            program_id=run.program_id,
            cohort_id=cohort_id,
            source_signal_id=signal_id,
            trigger_revision=cohort.revision,
            capability="cohort_investigation",
            status="deferred",
            defer_reason="provider_approval_required",
        )
        .on_conflict_do_nothing(
            index_elements=[
                P3TriggerOutbox.source_signal_id,
                P3TriggerOutbox.capability,
            ]
        )
    )

    for enrollment_id in eligible_ids:
        session.execute(
            pg_insert(FindingMembership)
            .values(
                institution_id=run.institution_id,
                program_id=run.program_id,
                finding_id=finding_id,
                finding_revision=1,
                enrollment_id=enrollment_id,
            )
            .on_conflict_do_nothing(
                constraint="uq_finding_membership_enrollment"
            )
        )

    return {
        "cohort_id": str(cohort_id),
        "signal_id": str(signal_id),
        "finding_id": str(finding_id),
        "revision": 1,
        "eligible_enrollment_count": len(eligible_ids),
        "evaluated_event_count": group["evaluated_count"],
        "affected_event_count": group["affected_count"],
        "missing_data_count": group["missing_count"],
        "coverage_status": coverage,
        "_created": finding_created,
    }


def generate_findings_from_policy_run(
    session: Session,
    *,
    institution_id,
    program_id,
    policy_run_id,
):
    """Generate idempotent cohort findings from one completed P2 policy run."""

    institution_id = _uuid(institution_id, "institution_id")
    program_id = _uuid(program_id, "program_id")
    policy_run_id = _uuid(policy_run_id, "policy_run_id")

    with _transaction(session):
        run = session.scalar(
            select(SupportPolicyRun)
            .where(
                SupportPolicyRun.id == policy_run_id,
                SupportPolicyRun.institution_id == institution_id,
                SupportPolicyRun.program_id == program_id,
            )
            .with_for_update()
        )

        if run is None:
            raise FindingGenerationNotFound(
                "The policy run was not found in the supplied scope."
            )

        if run.status != "completed" or run.completed_at is None:
            raise FindingGenerationEvidenceError(
                "Only completed policy runs can generate findings."
            )

        refresh = session.scalar(
            select(ConnectorRefreshRun).where(
                ConnectorRefreshRun.id == run.refresh_run_id,
                ConnectorRefreshRun.institution_id == institution_id,
            )
        )

        if (
            refresh is None
            or refresh.status != "succeeded"
            or refresh.completed_at is None
        ):
            raise FindingGenerationEvidenceError(
                "The associated connector refresh did not succeed."
            )

        policy = _load_policy(session, run)

        summary = run.result_summary
        revision_ids_raw = summary.get("source_event_revision_ids")

        if not isinstance(revision_ids_raw, list):
            raise FindingGenerationEvidenceError(
                "The policy run has no valid source revision list."
            )

        revision_ids = [
            _uuid(value, "source_event_revision_id")
            for value in revision_ids_raw
        ]

        if len(set(revision_ids)) != len(revision_ids):
            raise FindingGenerationEvidenceError(
                "The source revision list contains duplicates."
            )

        if not revision_ids:
            if run.evaluated_count != 0 or run.affected_count != 0:
                raise FindingGenerationEvidenceError(
                    "Policy run counts do not match its empty source list."
                )
            return {
                "policy_run_id": str(run.id),
                "created_count": 0,
                "findings": [],
            }

        rows = _load_source_rows(session, run, refresh, revision_ids)
        groups, evaluated_total, affected_total = _build_cohort_groups(
            rows, policy
        )

        if (
            evaluated_total != run.evaluated_count
            or affected_total != run.affected_count
        ):
            raise FindingGenerationEvidenceError(
                "Recalculated source counts do not match the P2 policy run."
            )

        findings = []
        created_count = 0
        for cohort_id in sorted(groups, key=str):
            result = _create_cohort_finding(
                session,
                run=run,
                refresh=refresh,
                cohort_id=cohort_id,
                group=groups[cohort_id],
            )
            if result is not None:
                if result.pop("_created"):
                    created_count += 1
                findings.append(result)

        session.flush()

        return {
            "policy_run_id": str(run.id),
            "evaluated_event_count": evaluated_total,
            "affected_event_count": affected_total,
            "created_count": created_count,
            "findings": findings,
        }

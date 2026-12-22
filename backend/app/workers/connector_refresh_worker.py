"""Background execution for institution-scoped connector refresh runs."""

import hashlib
import json
import sys
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select

from backend.app.db.session import get_session_factory
from backend.app.models.c02_controls import ConnectorRefreshRun
from backend.app.models.cases import SupportCase
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.learners import Enrollment, LearnerSourceAlias
from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorFeedHealth,
    ConnectorQuarantineRecord,
    SupportPolicyRun,
)
from backend.app.services.c02_control_service import (
    claim_connector_refresh,
    consume_workload_quota,
)
from backend.app.services.connector_adapter_service import (
    ConnectorAdapterError,
    execute_registered_adapter,
)
from backend.app.services.finding_generation_service import generate_findings_from_policy_run
from backend.app.services.policy_service import (
    resolve_published_support_policy,
)
from backend.app.services.case_service import (
    ActiveCaseConflict,
    create_support_case,
    record_case_evidence_update,
)
from backend.app.services.learning_event_service import (
    ingest_learning_event,
)
from backend.app.services.scope_service import (
    resolve_effective_access,
    scope_allows,
)


def _authorize(session, run, connector):
    """Recheck the requester's current authority from database records."""
    access = resolve_effective_access(
        session,
        user_id=run.requested_by,
        institution_id=run.institution_id,
    )

    if connector.program_id is None or not scope_allows(
        access,
        institution_id=run.institution_id,
        program_id=connector.program_id,
        required_roles={"technical_operator"},
    ):
        raise PermissionError("authorization_revoked")


def _published_configuration(session, connector):
    """Find exactly one published configuration for this connector."""
    rows = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            ConfigurationRevision.configuration_id == Configuration.id,
        )
        .where(
            Configuration.institution_id == connector.institution_id,
            Configuration.program_id == connector.program_id,
            Configuration.kind == "connector",
            Configuration.published_revision == ConfigurationRevision.revision,
            ConfigurationRevision.status == "published",
        )
    ).all()

    matches = []
    for config, revision in rows:
        content = revision.content
        if not isinstance(content, dict):
            continue

        configured_connector = content.get("connector_key")
        configured_id = content.get("connector_id")

        if (
            configured_connector == connector.connector_key
            or configured_id == str(connector.id)
        ):
            matches.append((config, revision))

    if len(matches) != 1:
        raise ConnectorAdapterError("published_configuration_unavailable")

    return matches[0]


def _parse_timestamp(value):
    if not isinstance(value, str):
        raise ConnectorAdapterError("invalid_connector_timestamp")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ConnectorAdapterError("invalid_connector_timestamp") from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ConnectorAdapterError("invalid_connector_timestamp")

    return parsed


def _record_validation_error(record, adapter_name):
    """Return a safe reason code for an invalid source record."""
    if not isinstance(record, dict):
        return "invalid_record_shape"

    required = {
        "external_event_id",
        "revision",
        "kind",
        "occurred_at",
    }
    if not required.issubset(record):
        return "missing_required_fields"

    if "enrollment_id" not in record and "external_student_id" not in record:
        return "missing_required_fields"

    if "enrollment_id" in record:
        try:
            UUID(str(record["enrollment_id"]))
        except (ValueError, TypeError, AttributeError):
            return "invalid_enrollment_id"
    else:
        external_student_id = record["external_student_id"]
        if (
            not isinstance(external_student_id, str)
            or not external_student_id
            or len(external_student_id) > 200
        ):
            return "invalid_external_student_id"

    event_id = record["external_event_id"]
    if (
        not isinstance(event_id, str)
        or not event_id
        or len(event_id) > 200
    ):
        return "invalid_external_event_id"

    revision = record["revision"]
    if (
        not isinstance(revision, int)
        or isinstance(revision, bool)
        or revision < 1
    ):
        return "invalid_source_revision"

    kind = record["kind"]
    if not isinstance(kind, str) or not kind or len(kind) > 100:
        return "invalid_event_kind"

    attendance_rate = record.get("attendance_rate")
    if kind.strip().lower().startswith("attendance") and attendance_rate is None:
        return "missing_attendance_rate"
    if attendance_rate is not None:
        if isinstance(attendance_rate, bool) or not isinstance(attendance_rate, (int, float)):
            return "invalid_attendance_rate"
        try:
            rate = Decimal(str(attendance_rate))
        except (InvalidOperation, ValueError):
            return "invalid_attendance_rate"
        if (
            not rate.is_finite()
            or rate < 0
            or rate > 100
            or rate != rate.quantize(Decimal("0.01"))
        ):
            return "invalid_attendance_rate"

    missed_submissions = record.get("missed_submissions")
    if missed_submissions is not None and (
        isinstance(missed_submissions, bool)
        or not isinstance(missed_submissions, int)
        or missed_submissions < 0
        or missed_submissions > 1000
    ):
        return "invalid_missed_submissions"

    if not isinstance(record.get("provenance", {}), dict):
        return "invalid_provenance"

    try:
        _parse_timestamp(record["occurred_at"])
    except ConnectorAdapterError:
        return "invalid_event_timestamp"

    if adapter_name == "fixture":
        if (
            not event_id.startswith("fixture:")
            or record.get("provenance", {}).get("source")
            != "synthetic_fixture"
        ):
            return "invalid_fixture_record"

    return None


def _quarantine_record(
    factory,
    *,
    institution_id,
    connector_id,
    run_id,
    record,
    reason_code,
):
    """Persist only a digest and structural metadata, never raw source data."""
    try:
        canonical = json.dumps(
            record,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        )
    except (TypeError, ValueError, RecursionError):
        canonical = repr(type(record))

    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    external_event_id = None
    source_revision = None
    safe_record = {"field_types": {}}

    if isinstance(record, dict):

        revision = record.get("revision")
        if (
            isinstance(revision, int)
            and not isinstance(revision, bool)
            and revision > 0
        ):
            source_revision = revision

        for key, value in list(record.items())[:30]:
            if isinstance(key, str):
                safe_record["field_types"][key[:80]] = type(value).__name__

    with factory.begin() as session:
        existing = session.execute(
            select(ConnectorQuarantineRecord).where(
                ConnectorQuarantineRecord.institution_id == institution_id,
                ConnectorQuarantineRecord.connector_id == connector_id,
                ConnectorQuarantineRecord.refresh_run_id == run_id,
                ConnectorQuarantineRecord.payload_digest == digest,
            )
        ).scalar_one_or_none()

        if existing is None:
            session.add(
                ConnectorQuarantineRecord(
                    institution_id=institution_id,
                    connector_id=connector_id,
                    refresh_run_id=run_id,
                    external_event_id=external_event_id,
                    source_revision=source_revision,
                    reason_code=reason_code,
                    payload_digest=digest,
                    safe_record=safe_record,
                    status="quarantined",
                )
            )

        run = session.execute(
            select(ConnectorRefreshRun)
            .where(ConnectorRefreshRun.id == run_id)
            .with_for_update()
        ).scalar_one()

        if run.status != "running":
            raise ConnectorAdapterError("refresh_run_not_active")

        run.records_seen += 1


def _mark_failed(factory, run_id, failure_code):
    with factory.begin() as session:
        run = session.execute(
            select(ConnectorRefreshRun)
            .where(ConnectorRefreshRun.id == run_id)
            .with_for_update()
        ).scalar_one_or_none()

        if run is not None and run.status == "running":
            now = datetime.now(timezone.utc)
            run.status = "failed"
            run.failure_code = failure_code[:100]
            run.completed_at = now

            health = session.execute(
                select(ConnectorFeedHealth)
                .where(
                    ConnectorFeedHealth.institution_id == run.institution_id,
                    ConnectorFeedHealth.connector_id == run.connector_id,
                )
                .with_for_update()
            ).scalar_one_or_none()

            if health is not None:
                health.status = (
                    "stale" if health.last_success_at is not None else "failed"
                )
                health.last_failure_code = failure_code[:100]
                health.last_attempt_at = now


def run_connector_refresh(run_id: UUID):
    """Execute one queued refresh. Returns a compact, non-sensitive result."""
    factory = get_session_factory()

    # Claim and commit the state transition before external network activity.
    with factory.begin() as session:
        existing = session.execute(
            select(ConnectorRefreshRun)
            .where(ConnectorRefreshRun.id == run_id)
            .with_for_update()
        ).scalar_one_or_none()

        if existing is None:
            raise LookupError("Refresh run not found.")

        if existing.status != "queued":
            return {"id": str(run_id), "status": existing.status}

        run = claim_connector_refresh(session, run_id=run_id)
        if run.status != "running":
            return {
                "id": str(run_id),
                "status": run.status,
                "failure_code": run.failure_code,
            }

    policy_run_id = None
    policy_institution_id = None
    policy_program_id = None

    try:
        # Load connector, verify fresh access and locate its exact published
        # configuration. Consume quota before making an external request.
        with factory.begin() as session:
            run = session.get(ConnectorRefreshRun, run_id)
            connector = session.execute(
                select(Connector).where(
                    Connector.id == run.connector_id,
                    Connector.institution_id == run.institution_id,
                    Connector.status == "active",
                )
            ).scalar_one_or_none()

            if connector is None:
                raise ConnectorAdapterError("connector_unavailable")

            _authorize(session, run, connector)
            config, revision = _published_configuration(session, connector)

            consume_workload_quota(
                session,
                institution_id=run.institution_id,
                workload_key="connector_refresh",
                units=1,
            )

            institution_id = run.institution_id
            connector_id = connector.id
            program_id = connector.program_id
            connector_key = connector.connector_key
            content = revision.content
            credential_binding = revision.credential_binding
            configuration_id = config.id
            configuration_revision = revision.revision
            configuration_hash = revision.content_hash

            now = datetime.now(timezone.utc)
            health = session.execute(
                select(ConnectorFeedHealth)
                .where(
                    ConnectorFeedHealth.institution_id == institution_id,
                    ConnectorFeedHealth.connector_id == connector_id,
                )
                .with_for_update()
            ).scalar_one_or_none()

            if health is None:
                health = ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=connector_id,
                    status="never_synced",
                    freshness_limit_seconds=86400,
                    last_attempt_at=now,
                )
                session.add(health)
            else:
                health.last_attempt_at = now
                if health.last_success_at is not None:
                    age = (now - health.last_success_at).total_seconds()
                    health.status = (
                        "stale"
                        if age > health.freshness_limit_seconds
                        else "fresh"
                    )
                else:
                    health.status = "never_synced"

            health.last_failure_code = None
            checkpoint = session.execute(
                select(ConnectorCheckpoint).where(
                    ConnectorCheckpoint.institution_id == institution_id,
                    ConnectorCheckpoint.connector_id == connector_id,
                )
            ).scalar_one_or_none()
            source_cursor = (
                checkpoint.source_watermark if checkpoint is not None else None
            )

        records, watermark = execute_registered_adapter(
            institution_id=institution_id,
            content=content,
            credential_binding=credential_binding,
            cursor=source_cursor,
        )

        adapter_name = content.get("adapter")
        created = 0
        updated = 0
        quarantined = 0
        processed_revision_ids = []

        field_mappings = content.get("field_mappings", {})

        for record in records:
            # Apply the exact published revision's canonical-to-source mappings.
            # Keep the original record for digest-only quarantine evidence.
            mapped_record = dict(record) if isinstance(record, dict) else record
            if isinstance(mapped_record, dict):
                for canonical_field, source_field in field_mappings.items():
                    if source_field in record:
                        mapped_record[canonical_field] = record[source_field]

            # Recheck permission and the exact published configuration before
            # every write. A revoked grant or withdrawn revision stops the run.
            with factory() as session:
                current_run = session.get(ConnectorRefreshRun, run_id)
                current_connector = session.execute(
                    select(Connector).where(
                        Connector.id == connector_id,
                        Connector.institution_id == institution_id,
                        Connector.status == "active",
                    )
                ).scalar_one_or_none()

                if current_run is None or current_run.status != "running":
                    raise ConnectorAdapterError("refresh_run_not_active")

                if current_connector is None:
                    raise ConnectorAdapterError("connector_unavailable")

                _authorize(session, current_run, current_connector)

                current_config = session.execute(
                    select(Configuration, ConfigurationRevision)
                    .join(
                        ConfigurationRevision,
                        ConfigurationRevision.configuration_id == Configuration.id,
                    )
                    .where(
                        Configuration.id == configuration_id,
                        Configuration.institution_id == institution_id,
                        Configuration.program_id == program_id,
                        Configuration.kind == "connector",
                        Configuration.published_revision == configuration_revision,
                        ConfigurationRevision.revision == configuration_revision,
                        ConfigurationRevision.status == "published",
                        ConfigurationRevision.content_hash == configuration_hash,
                    )
                ).first()

                if current_config is None:
                    raise ConnectorAdapterError("configuration_withdrawn")

            reason_code = _record_validation_error(mapped_record, adapter_name)
            if reason_code is not None:
                _quarantine_record(
                    factory,
                    institution_id=institution_id,
                    connector_id=connector_id,
                    run_id=run_id,
                    record=record,
                    reason_code=reason_code,
                )
                quarantined += 1
                continue

            if "enrollment_id" in mapped_record:
                enrollment_id = UUID(str(mapped_record["enrollment_id"]))
            else:
                # Resolve the external identity within this institution and
                # connector, then require exactly one active enrollment in
                # the connector's program.
                with factory() as identity_session:
                    alias = identity_session.scalar(
                        select(LearnerSourceAlias).where(
                            LearnerSourceAlias.institution_id == institution_id,
                            LearnerSourceAlias.connector_key == connector_key,
                            LearnerSourceAlias.external_entity_key
                            == mapped_record["external_student_id"],
                        )
                    )

                    matching_enrollments = []
                    if alias is not None:
                        matching_enrollments = identity_session.scalars(
                            select(Enrollment.id).where(
                                Enrollment.institution_id == institution_id,
                                Enrollment.learner_id == alias.learner_id,
                                Enrollment.program_id == program_id,
                                Enrollment.status == "active",
                            )
                        ).all()

                if not matching_enrollments:
                    identity_error = "identity_not_found"
                elif len(matching_enrollments) > 1:
                    identity_error = "identity_ambiguous"
                else:
                    identity_error = None

                if identity_error is not None:
                    _quarantine_record(
                        factory,
                        institution_id=institution_id,
                        connector_id=connector_id,
                        run_id=run_id,
                        record=record,
                        reason_code=identity_error,
                    )
                    quarantined += 1
                    if identity_error == "identity_ambiguous":
                        # Stop the feed: do not advance its checkpoint past an
                        # event whose learner identity cannot be resolved.
                        raise ConnectorAdapterError("identity_ambiguous")
                    continue

                enrollment_id = matching_enrollments[0]

            occurred_at = _parse_timestamp(mapped_record["occurred_at"])
            provenance = mapped_record.get("provenance", {})

            # This service owns its transaction; use a fresh session for each
            # event so a partially completed batch remains safely revisioned.
            with factory() as event_session:
                revision_record, event_created = ingest_learning_event(
                    event_session,
                    institution_id=institution_id,
                    program_id=program_id,
                    connector_id=connector_id,
                    enrollment_id=enrollment_id,
                    external_event_id=mapped_record["external_event_id"],
                    revision=mapped_record["revision"],
                    kind=mapped_record["kind"],
                    occurred_at=occurred_at,
                    attendance_rate=mapped_record.get("attendance_rate"),
                    missed_submissions=mapped_record.get("missed_submissions"),
                    provenance={
                        **provenance,
                        "connector_key": connector_key,
                        "configuration_revision": configuration_revision,
                    },
                    return_status=True,
                )

            if event_created:
                processed_revision_ids.append(revision_record.id)
                if mapped_record["revision"] == 1:
                    created += 1
                else:
                    updated += 1

            with factory.begin() as session:
                run = session.execute(
                    select(ConnectorRefreshRun)
                    .where(ConnectorRefreshRun.id == run_id)
                    .with_for_update()
                ).scalar_one()

                if run.status != "running":
                    raise ConnectorAdapterError("refresh_run_not_active")

                run.records_seen += 1
                run.records_created += int(
                    event_created and mapped_record["revision"] == 1
                )
                run.records_updated += int(
                    event_created and mapped_record["revision"] > 1
                )


        with factory.begin() as session:
            run = session.execute(
                select(ConnectorRefreshRun)
                .where(ConnectorRefreshRun.id == run_id)
                .with_for_update()
            ).scalar_one()

            if run.status != "running":
                raise ConnectorAdapterError("refresh_run_not_active")

            # Evaluate this refresh's committed event revisions against the
            # exact currently published policy for this program.
            published_policy = resolve_published_support_policy(
                session,
                institution_id=run.institution_id,
                program_id=program_id,
            )

            # Material evidence updates are independent of policy publication.
            event_rows = []
            if processed_revision_ids:
                event_rows = session.execute(
                    select(
                        LearningEventRevision,
                        LearningEvent,
                        Enrollment,
                    )
                    .join(
                        LearningEvent,
                        LearningEventRevision.learning_event_id
                        == LearningEvent.id,
                    )
                    .join(
                        Enrollment,
                        LearningEvent.enrollment_id == Enrollment.id,
                    )
                    .where(
                        LearningEventRevision.id.in_(processed_revision_ids),
                        LearningEvent.institution_id == run.institution_id,
                        LearningEvent.program_id == program_id,
                        Enrollment.institution_id == run.institution_id,
                        Enrollment.program_id == program_id,
                    )
                ).all()

            # Material evidence updates trigger learner-case preparation.
            # Group revisions by enrollment so each case receives one
            # revision for this refresh batch, avoiding stale intermediate
            # trigger revisions when several records arrive together.
            revisions_by_enrollment = {}
            for revision_row, event, enrollment in event_rows:
                # A change is material if the current revision contains
                # attendance/submission evidence, or removes evidence
                # that existed in the immediately preceding revision.
                previous = None
                if revision_row.revision > 1:
                    previous = session.scalar(
                        select(LearningEventRevision).where(
                            LearningEventRevision.learning_event_id
                            == revision_row.learning_event_id,
                            LearningEventRevision.revision
                            == revision_row.revision - 1,
                        )
                    )

                if previous is None:
                    material_change = (
                        revision_row.attendance_rate is not None
                        or revision_row.missed_submissions is not None
                    )
                else:
                    material_change = (
                        revision_row.attendance_rate
                        != previous.attendance_rate
                        or revision_row.missed_submissions
                        != previous.missed_submissions
                    )

                if not material_change:
                    continue

                revisions_by_enrollment.setdefault(
                    enrollment.id, []
                ).append(revision_row.id)

            for enrollment_id, revision_ids in revisions_by_enrollment.items():
                record_case_evidence_update(
                    session,
                    institution_id=run.institution_id,
                    program_id=program_id,
                    enrollment_id=enrollment_id,
                    learning_event_revision_ids=revision_ids,
                    actor_id="connector-evidence-worker",
                    correlation_id=run.id,
                )

            if published_policy is not None:
                decision_policy = published_policy["policy"]["decision"]
                threshold = decision_policy["priority_attendance_below"]
                threshold_decimal = Decimal(str(threshold))
                missed_threshold = decision_policy[
                    "priority_missed_submissions_at_least"
                ]

                evaluated_count = 0
                affected_count = 0
                records_with_attendance = 0
                records_missing_attendance = 0
                records_with_missed = 0
                records_missing_missed = 0
                decision_missing_count = 0
                attendance_total = Decimal("0")
                cases_created = 0
                handled_enrollments = set()
                concern = (
                    "Policy priority outreach "
                    "(attendance and missed submissions)"
                )
                cohorts = {}

                for revision_row, event, enrollment in event_rows:
                    cohort_key = (
                        str(enrollment.cohort_id)
                        if enrollment.cohort_id is not None
                        else "unassigned"
                    )
                    stats = cohorts.setdefault(
                        cohort_key,
                        {
                            "event_records": 0,
                            "evaluated_count": 0,
                            "affected_count": 0,
                            "records_with_attendance": 0,
                            "records_missing_attendance": 0,
                            "records_with_missed_submissions": 0,
                            "records_missing_missed_submissions": 0,
                            "decision_missing_data_count": 0,
                            "attendance_total": Decimal("0"),
                        },
                    )
                    stats["event_records"] += 1

                    rate = revision_row.attendance_rate
                    missed = revision_row.missed_submissions

                    if rate is None:
                        records_missing_attendance += 1
                        stats["records_missing_attendance"] += 1
                    else:
                        rate = Decimal(rate)
                        records_with_attendance += 1
                        stats["records_with_attendance"] += 1
                        attendance_total += rate
                        stats["attendance_total"] += rate

                    if missed is None:
                        records_missing_missed += 1
                        stats["records_missing_missed_submissions"] += 1
                    else:
                        records_with_missed += 1
                        stats["records_with_missed_submissions"] += 1

                    # Missing either input means the decision is not evaluable.
                    if rate is None or missed is None:
                        decision_missing_count += 1
                        stats["decision_missing_data_count"] += 1
                        continue

                    evaluated_count += 1
                    stats["evaluated_count"] += 1

                    eligible = (
                        rate < threshold_decimal
                        and missed >= missed_threshold
                    )
                    if not eligible:
                        continue

                    affected_count += 1
                    stats["affected_count"] += 1

                    # One active policy case per enrollment and concern.
                    if enrollment.id in handled_enrollments:
                        continue
                    handled_enrollments.add(enrollment.id)

                    existing_case = session.scalar(
                        select(SupportCase.id).where(
                            SupportCase.institution_id == run.institution_id,
                            SupportCase.program_id == program_id,
                            SupportCase.enrollment_id == enrollment.id,
                            SupportCase.concern == concern,
                            SupportCase.status != "resolved",
                        )
                    )
                    if existing_case is not None:
                        continue

                    try:
                        with session.begin_nested():
                            create_support_case(
                                session,
                                institution_id=run.institution_id,
                                program_id=program_id,
                                enrollment_id=enrollment.id,
                                concern=concern,
                                actor_id="connector-policy-worker",
                                correlation_id=run.id,
                            )
                        cases_created += 1
                    except ActiveCaseConflict:
                        # A concurrent worker already created the active case.
                        pass

                cohort_summary = {}
                for cohort_key, stats in cohorts.items():
                    attendance_count = stats["records_with_attendance"]
                    cohort_summary[cohort_key] = {
                        "event_records": stats["event_records"],
                        "evaluated_count": stats["evaluated_count"],
                        "affected_count": stats["affected_count"],
                        "records_with_attendance": attendance_count,
                        "records_missing_attendance": (
                            stats["records_missing_attendance"]
                        ),
                        "records_with_missed_submissions": (
                            stats["records_with_missed_submissions"]
                        ),
                        "records_missing_missed_submissions": (
                            stats["records_missing_missed_submissions"]
                        ),
                        "decision_missing_data_count": (
                            stats["decision_missing_data_count"]
                        ),
                        "mean_attendance_rate": (
                            round(
                                float(stats["attendance_total"] / attendance_count),
                                2,
                            )
                            if attendance_count else None
                        ),
                    }

                evaluation_time = datetime.now(timezone.utc)
                policy_run = SupportPolicyRun(
                        institution_id=run.institution_id,
                        program_id=program_id,
                        configuration_id=UUID(
                            published_policy["configuration_id"]
                        ),
                        configuration_revision=published_policy["revision"],
                        refresh_run_id=run.id,
                        status="completed",
                        evaluated_count=evaluated_count,
                        affected_count=affected_count,
                        result_summary={
                            "metric": "priority_outreach_eligibility",
                            "unit": "source_event_records",
                            "threshold": {
                                "operator": "below",
                                "value": threshold,
                            },
                            "priority_threshold": threshold,
                            "missed_submissions_threshold": missed_threshold,
                            "records_with_attendance": records_with_attendance,
                            "records_missing_attendance": records_missing_attendance,
                            "records_with_missed_submissions": records_with_missed,
                            "records_missing_missed_submissions": records_missing_missed,
                            "decision_missing_data_count": decision_missing_count,
                            "mean_attendance_rate": (
                                round(
                                    float(attendance_total / records_with_attendance),
                                    2,
                                )
                                if records_with_attendance else None
                            ),
                            "cases_created": cases_created,
                            "cohorts": cohort_summary,
                            "policy_content_hash": published_policy["content_hash"],
                            "source_event_revision_ids": [
                                str(row[0].id) for row in event_rows
                            ],
                        },
                        started_at=evaluation_time,
                        completed_at=evaluation_time,
                    )
                session.add(policy_run)
                session.flush()
                policy_run_id = policy_run.id
                policy_institution_id = policy_run.institution_id
                policy_program_id = policy_run.program_id

            now = datetime.now(timezone.utc)
            run.source_watermark = watermark
            run.status = "succeeded"
            run.failure_code = None
            run.completed_at = now

            checkpoint = session.execute(
                select(ConnectorCheckpoint)
                .where(
                    ConnectorCheckpoint.institution_id == run.institution_id,
                    ConnectorCheckpoint.connector_id == run.connector_id,
                )
                .with_for_update()
            ).scalar_one_or_none()

            if checkpoint is None:
                checkpoint = ConnectorCheckpoint(
                    institution_id=run.institution_id,
                    connector_id=run.connector_id,
                )
                session.add(checkpoint)

            checkpoint.source_watermark = watermark
            checkpoint.last_successful_run_id = run.id
            checkpoint.configuration_id = configuration_id
            checkpoint.configuration_revision = configuration_revision
            checkpoint.program_id = program_id
            checkpoint.updated_at = now

            health = session.execute(
                select(ConnectorFeedHealth)
                .where(
                    ConnectorFeedHealth.institution_id == run.institution_id,
                    ConnectorFeedHealth.connector_id == run.connector_id,
                )
                .with_for_update()
            ).scalar_one_or_none()

            if health is None:
                health = ConnectorFeedHealth(
                    institution_id=run.institution_id,
                    connector_id=run.connector_id,
                )
                session.add(health)

            health.status = "fresh"
            health.last_attempt_at = now
            health.last_success_at = now
            health.last_failure_code = None

        if policy_run_id is not None:
            try:
                with factory.begin() as session:
                    generate_findings_from_policy_run(
                        session,
                        institution_id=policy_institution_id,
                        program_id=policy_program_id,
                        policy_run_id=policy_run_id,
                    )
                    policy_run = session.execute(
                        select(SupportPolicyRun)
                        .where(SupportPolicyRun.id == policy_run_id)
                        .with_for_update()
                    ).scalar_one()
                    policy_run.findings_generation_status = "completed"
                    policy_run.findings_generation_failure_code = None
            except Exception:
                import traceback
                traceback.print_exc()
                try:
                    with factory.begin() as session:
                        policy_run = session.execute(
                            select(SupportPolicyRun)
                            .where(SupportPolicyRun.id == policy_run_id)
                            .with_for_update()
                        ).scalar_one()
                        policy_run.findings_generation_status = "failed"
                        policy_run.findings_generation_failure_code = (
                            "findings_generation_failed"
                        )
                except Exception:
                    traceback.print_exc()

        return {
            "id": str(run_id),
            "status": "succeeded",
            "records_seen": len(records),
            "records_created": created,
            "records_updated": updated,
            "records_quarantined": quarantined,
        }

    except PermissionError:
        _mark_failed(factory, run_id, "authorization_revoked")
        return {"id": str(run_id), "status": "failed",
                "failure_code": "authorization_revoked"}

    except ConnectorAdapterError as error:
        _mark_failed(factory, run_id, str(error))
        return {"id": str(run_id), "status": "failed",
                "failure_code": str(error)}

    except Exception:
        import traceback
        traceback.print_exc()
        # Diagnostic only: keep the safe API failure response.
        _mark_failed(factory, run_id, "connector_execution_failed")
        return {"id": str(run_id), "status": "failed",
                "failure_code": "connector_execution_failed"}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python -m backend.app.workers.connector_refresh_worker RUN_ID"
        )

    result = run_connector_refresh(UUID(sys.argv[1]))
    print(result)

"""P5 operational readiness, retention policy, and rollout disposition services."""

import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.app.models.cases import CaseEvent
from backend.app.models.idempotency import IdempotencyRecord
from backend.app.models.p4_coordination import InterventionDeliveryAttempt
from backend.app.models.p5_outcomes import (
    IdpGroupMappingEvent,
    OperationalReadinessRecord,
    RetentionPolicy,
)
from backend.app.services.scope_service import EffectiveAccess, scope_allows


READINESS_VIEW_ROLES = {
    "academic_operations_manager",
    "auditor",
    "technical_operator",
    "configuration_administrator",
    "access_administrator",
}

READINESS_ADMIN_ROLES = {
    "academic_operations_manager",
    "technical_operator",
    "configuration_administrator",
}

PROVISIONAL_TARGETS = {
    "note": "Provisional engineering targets only; formal SLA/RTO/RPO targets require customer sign-off.",
    "outcomes_p95_ms": 500,
    "load_error_rate_max": 0.0,
    "restore_rto_seconds": 60,
    "ephemeral_idempotency_days": 30,
    "audit_ledger_retention_days": 2555,
}


class ReadinessError(Exception):
    """Base error for P5 operational readiness operations."""


class ReadinessValidationError(ReadinessError):
    """Invalid retention or readiness parameters."""


class ReadinessPolicyBlock(ReadinessError):
    """Rollout approval blocked until customer targets and recovery proof pass."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _transaction(session: Session):
    return nullcontext() if session.in_transaction() else session.begin()


def require_readiness_access(
    access: EffectiveAccess,
    *,
    institution_id: uuid.UUID,
    admin: bool = False,
) -> None:
    roles = READINESS_ADMIN_ROLES if admin else READINESS_VIEW_ROLES
    if not scope_allows(
        access,
        institution_id=institution_id,
        required_roles=roles,
    ):
        raise PermissionError(
            "Operational readiness action requires authorized governance scope."
        )


def _serialize_policy(policy: RetentionPolicy) -> dict:
    return {
        "id": str(policy.id),
        "institution_id": str(policy.institution_id),
        "policy_key": policy.policy_key,
        "ephemeral_idempotency_days": policy.ephemeral_idempotency_days,
        "audit_ledger_retention_days": policy.audit_ledger_retention_days,
        "targets_customer_approved": policy.targets_customer_approved,
        "revision": policy.revision,
        "updated_at": policy.updated_at.isoformat(),
    }


def _serialize_record(record: OperationalReadinessRecord) -> dict:
    return {
        "id": str(record.id),
        "institution_id": str(record.institution_id),
        "record_type": record.record_type,
        "status": record.status,
        "targets_customer_approved": record.targets_customer_approved,
        "provisional_targets": record.provisional_targets,
        "measured_metrics": record.measured_metrics,
        "evidence_reference": record.evidence_reference,
        "notes": record.notes,
        "recorded_by": str(record.recorded_by),
        "correlation_id": str(record.correlation_id),
        "recorded_at": record.recorded_at.isoformat(),
    }


def upsert_retention_policy(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    ephemeral_idempotency_days: int = 30,
    audit_ledger_retention_days: int = 2555,
    targets_customer_approved: bool = False,
    policy_key: str = "default",
) -> dict:
    """Create or update institution retention policy distinguishing ephemeral vs statutory data."""
    if ephemeral_idempotency_days < 1:
        raise ReadinessValidationError("ephemeral_idempotency_days must be >= 1.")
    if audit_ledger_retention_days < 365:
        raise ReadinessValidationError(
            "audit_ledger_retention_days must be at least 365 days."
        )

    with _transaction(session):
        policy = session.execute(
            select(RetentionPolicy)
            .where(
                RetentionPolicy.institution_id == institution_id,
                RetentionPolicy.policy_key == policy_key,
            )
            .with_for_update()
        ).scalar_one_or_none()

        now = _utc_now()
        if policy is None:
            policy = RetentionPolicy(
                institution_id=institution_id,
                policy_key=policy_key,
                ephemeral_idempotency_days=ephemeral_idempotency_days,
                audit_ledger_retention_days=audit_ledger_retention_days,
                targets_customer_approved=bool(targets_customer_approved),
                revision=1,
                updated_by=actor_id,
            )
            session.add(policy)
        else:
            policy.ephemeral_idempotency_days = ephemeral_idempotency_days
            policy.audit_ledger_retention_days = audit_ledger_retention_days
            policy.targets_customer_approved = bool(targets_customer_approved)
            policy.revision += 1
            policy.updated_by = actor_id
            policy.updated_at = now
        session.flush()
        return _serialize_policy(policy)


def run_retention_evaluation(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    dry_run: bool = True,
    now: datetime | None = None,
) -> dict:
    """Evaluate (or purge) expired ephemeral records while preserving immutable ledgers."""
    eval_now = now or _utc_now()

    with _transaction(session):
        policy = session.execute(
            select(RetentionPolicy).where(
                RetentionPolicy.institution_id == institution_id,
                RetentionPolicy.policy_key == "default",
            )
        ).scalar_one_or_none()

        ephemeral_days = (
            policy.ephemeral_idempotency_days if policy is not None else 30
        )
        audit_days = (
            policy.audit_ledger_retention_days if policy is not None else 2555
        )
        targets_approved = (
            policy.targets_customer_approved if policy is not None else False
        )
        cutoff = eval_now - timedelta(days=ephemeral_days)

        eligible_ephemeral = (
            session.scalar(
                select(func.count(IdempotencyRecord.id)).where(
                    IdempotencyRecord.institution_id == institution_id,
                    IdempotencyRecord.created_at < cutoff,
                )
            )
            or 0
        )

        # Immutable statutory ledgers are never deleted by retention purge
        preserved_case_events = (
            session.scalar(
                select(func.count(CaseEvent.id)).where(
                    CaseEvent.institution_id == institution_id
                )
            )
            or 0
        )
        preserved_delivery_attempts = (
            session.scalar(
                select(func.count(InterventionDeliveryAttempt.id)).where(
                    InterventionDeliveryAttempt.institution_id == institution_id
                )
            )
            or 0
        )
        preserved_idp_events = (
            session.scalar(
                select(func.count(IdpGroupMappingEvent.id)).where(
                    IdpGroupMappingEvent.institution_id == institution_id
                )
            )
            or 0
        )

        purged_ephemeral = 0
        if not dry_run and eligible_ephemeral > 0:
            res = session.execute(
                delete(IdempotencyRecord).where(
                    IdempotencyRecord.institution_id == institution_id,
                    IdempotencyRecord.created_at < cutoff,
                )
            )
            purged_ephemeral = res.rowcount or 0

        metrics = {
            "dry_run": bool(dry_run),
            "cutoff_utc": cutoff.isoformat(),
            "ephemeral_idempotency_days": ephemeral_days,
            "audit_ledger_retention_days": audit_days,
            "eligible_ephemeral_idempotency_records": eligible_ephemeral,
            "purged_ephemeral_idempotency_records": purged_ephemeral,
            "preserved_case_events": preserved_case_events,
            "preserved_delivery_attempts": preserved_delivery_attempts,
            "preserved_idp_mapping_events": preserved_idp_events,
            "immutable_ledgers_untouched": True,
        }
        record = OperationalReadinessRecord(
            institution_id=institution_id,
            record_type="retention_run",
            status="passed",
            targets_customer_approved=targets_approved,
            provisional_targets=PROVISIONAL_TARGETS,
            measured_metrics=metrics,
            evidence_reference="retention-policy:ephemeral-only",
            notes=(
                "Dry run completed cleanly; immutable ledgers untouched."
                if dry_run
                else f"Purged {purged_ephemeral} expired idempotency records; immutable ledgers untouched."
            ),
            recorded_by=actor_id,
        )
        session.add(record)
        session.flush()
        return _serialize_record(record)


def record_readiness_measurement(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    record_type: str,
    status: str,
    measured_metrics: dict,
    targets_customer_approved: bool = False,
    evidence_reference: str | None = None,
    notes: str | None = None,
) -> dict:
    """Persist an append-only benchmark, restore drill, or disposition measurement."""
    if record_type not in {"load_benchmark", "restore_drill", "retention_run", "rollout_disposition"}:
        raise ReadinessValidationError("Unsupported readiness record_type.")
    if record_type == "rollout_disposition":
        return set_rollout_disposition(
            session,
            actor_id=actor_id,
            institution_id=institution_id,
            disposition=status,
            targets_customer_approved=targets_customer_approved,
            evidence_reference=evidence_reference,
            notes=notes,
        )
    if status not in {"passed", "failed"}:
        raise ReadinessValidationError("Measurement status must be passed or failed.")

    with _transaction(session):
        record = OperationalReadinessRecord(
            institution_id=institution_id,
            record_type=record_type,
            status=status,
            targets_customer_approved=bool(targets_customer_approved),
            provisional_targets=PROVISIONAL_TARGETS,
            measured_metrics=dict(measured_metrics or {}),
            evidence_reference=evidence_reference,
            notes=notes,
            recorded_by=actor_id,
        )
        session.add(record)
        session.flush()
        return _serialize_record(record)


def set_rollout_disposition(
    session: Session,
    *,
    actor_id: uuid.UUID,
    institution_id: uuid.UUID,
    disposition: str,
    targets_customer_approved: bool = False,
    evidence_reference: str | None = None,
    notes: str | None = None,
) -> dict:
    """Record accountable rollout disposition; blocks approval if targets or recovery proof lack sign-off."""
    if disposition not in {"open", "conditional", "approved"}:
        raise ReadinessValidationError(
            "Rollout disposition must be open, conditional, or approved."
        )

    with _transaction(session):
        policy = session.execute(
            select(RetentionPolicy).where(
                RetentionPolicy.institution_id == institution_id,
                RetentionPolicy.policy_key == "default",
            )
        ).scalar_one_or_none()
        latest_load = session.execute(
            select(OperationalReadinessRecord)
            .where(
                OperationalReadinessRecord.institution_id == institution_id,
                OperationalReadinessRecord.record_type == "load_benchmark",
            )
            .order_by(OperationalReadinessRecord.recorded_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        latest_restore = session.execute(
            select(OperationalReadinessRecord)
            .where(
                OperationalReadinessRecord.institution_id == institution_id,
                OperationalReadinessRecord.record_type == "restore_drill",
            )
            .order_by(OperationalReadinessRecord.recorded_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        latest_retention = session.execute(
            select(OperationalReadinessRecord)
            .where(
                OperationalReadinessRecord.institution_id == institution_id,
                OperationalReadinessRecord.record_type == "retention_run",
            )
            .order_by(OperationalReadinessRecord.recorded_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        effective_approved_targets = bool(targets_customer_approved) and bool(
            policy is not None and policy.targets_customer_approved
        )

        blockers: list[str] = []
        if not effective_approved_targets:
            blockers.append(
                "Customer-approved SLA, load, recovery (RTO/RPO), and retention targets are missing."
            )
        if latest_load is None or latest_load.status != "passed":
            blockers.append("Passing load benchmark evidence is missing.")
        if latest_restore is None or latest_restore.status != "passed":
            blockers.append("Passing backup and restore drill evidence is missing.")
        if latest_retention is None or latest_retention.status != "passed":
            blockers.append("Passing retention policy evaluation is missing.")

        if disposition == "approved" and blockers:
            raise ReadinessPolicyBlock(
                "Cannot approve rollout: " + " ".join(blockers)
            )

        record = OperationalReadinessRecord(
            institution_id=institution_id,
            record_type="rollout_disposition",
            status=disposition,
            targets_customer_approved=effective_approved_targets,
            provisional_targets=PROVISIONAL_TARGETS,
            measured_metrics={
                "disposition": disposition,
                "blockers": blockers,
                "has_passing_load_benchmark": bool(
                    latest_load and latest_load.status == "passed"
                ),
                "has_passing_restore_drill": bool(
                    latest_restore and latest_restore.status == "passed"
                ),
                "has_passing_retention_run": bool(
                    latest_retention and latest_retention.status == "passed"
                ),
            },
            evidence_reference=evidence_reference,
            notes=notes,
            recorded_by=actor_id,
        )
        session.add(record)
        session.flush()
        return _serialize_record(record)


def get_readiness_overview(
    session: Session,
    *,
    institution_id: uuid.UUID,
) -> dict:
    """Return current retention policy, latest operational measurements, and rollout disposition."""
    policy = session.execute(
        select(RetentionPolicy).where(
            RetentionPolicy.institution_id == institution_id,
            RetentionPolicy.policy_key == "default",
        )
    ).scalar_one_or_none()
    records = session.execute(
        select(OperationalReadinessRecord)
        .where(OperationalReadinessRecord.institution_id == institution_id)
        .order_by(OperationalReadinessRecord.recorded_at.desc())
        .limit(50)
    ).scalars().all()

    latest_by_type = {}
    for rec in records:
        if rec.record_type not in latest_by_type:
            latest_by_type[rec.record_type] = _serialize_record(rec)

    latest_disp = latest_by_type.get("rollout_disposition")
    current_status = latest_disp["status"] if latest_disp else "open"

    return {
        "institution_id": str(institution_id),
        "rollout_disposition": current_status,
        "targets_customer_approved": bool(
            policy.targets_customer_approved if policy is not None else False
        ),
        "provisional_targets": PROVISIONAL_TARGETS,
        "retention_policy": _serialize_policy(policy) if policy is not None else None,
        "latest_by_type": latest_by_type,
        "records": [_serialize_record(r) for r in records],
    }

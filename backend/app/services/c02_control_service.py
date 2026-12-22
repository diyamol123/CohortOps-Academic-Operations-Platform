"""Institution-scoped C02 quota, connector refresh and identity review controls."""

import math
import re
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.app.models.c02_controls import (
    WorkloadQuotaPolicy,
    WorkloadQuotaUsage,
    ConnectorRefreshRun,
    IdentityReconciliationProposal,
)
from backend.app.models.learning_events import Connector
from backend.app.models.access import AccessGrant, UserIdentity


SAFE_EVIDENCE_KEYS = {
    "source_system",
    "match_method",
    "confidence_band",
    "reference_code",
}


def _now():
    return datetime.now(timezone.utc)


def _require_role(access, institution_id, roles, program_id=None):
    from backend.app.services.scope_service import scope_allows

    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles=set(roles),
    ):
        raise PermissionError("Insufficient scoped authority.")


def create_quota_policy(
    session, *, access, institution_id, workload_key, max_units, window_seconds
):
    _require_role(
        access, institution_id, {"configuration_administrator"}
    )

    workload_key = workload_key.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", workload_key):
        raise ValueError("Invalid workload key.")
    if max_units < 1 or window_seconds < 1:
        raise ValueError("Quota limits must be positive.")

    existing = session.execute(
        select(WorkloadQuotaPolicy).where(
            WorkloadQuotaPolicy.institution_id == institution_id,
            WorkloadQuotaPolicy.workload_key == workload_key,
        ).with_for_update()
    ).scalar_one_or_none()

    if existing:
        existing.max_units = max_units
        existing.window_seconds = window_seconds
        existing.enabled = True
        existing.revision += 1
        existing.updated_at = _now()
        return existing

    policy = WorkloadQuotaPolicy(
        institution_id=institution_id,
        workload_key=workload_key,
        max_units=max_units,
        window_seconds=window_seconds,
        enabled=True,
        revision=1,
    )
    session.add(policy)
    session.flush()
    return policy


def consume_workload_quota(
    session, *, institution_id, workload_key, units=1, now=None
):
    """Atomically account for usage; call before each billable workload."""

    if units < 1:
        raise ValueError("Units must be positive.")

    now = now or _now()
    policy = session.execute(
        select(WorkloadQuotaPolicy)
        .where(
            WorkloadQuotaPolicy.institution_id == institution_id,
            WorkloadQuotaPolicy.workload_key == workload_key,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if policy is None or not policy.enabled:
        raise PermissionError("Workload is not enabled for this institution.")

    epoch = math.floor(now.timestamp() / policy.window_seconds)
    window_start = datetime.fromtimestamp(
        epoch * policy.window_seconds, tz=timezone.utc
    )

    session.execute(
        pg_insert(WorkloadQuotaUsage)
        .values(
            institution_id=institution_id,
            policy_id=policy.id,
            window_start=window_start,
            used_units=0,
            reserved_units=0,
        )
        .on_conflict_do_nothing(
            index_elements=["policy_id", "window_start"]
        )
    )

    usage = session.execute(
        select(WorkloadQuotaUsage)
        .where(
            WorkloadQuotaUsage.institution_id == institution_id,
            WorkloadQuotaUsage.policy_id == policy.id,
            WorkloadQuotaUsage.window_start == window_start,
        )
        .with_for_update()
    ).scalar_one()

    if usage.used_units + usage.reserved_units + units > policy.max_units:
        raise ValueError("Institution workload quota exceeded.")

    usage.used_units += units
    usage.updated_at = now
    session.flush()
    return usage


def queue_connector_refresh(
    session, *, access, actor_id, institution_id, connector_id
):
    # Never trust a caller-supplied access snapshot for a new operation.
    # Resolve the actor's current grants directly from the database.
    from backend.app.services.scope_service import resolve_effective_access

    fresh_access = resolve_effective_access(
        session,
        user_id=actor_id,
        institution_id=institution_id,
    )

    connector = session.execute(
        select(Connector)
        .where(
            Connector.id == connector_id,
            Connector.institution_id == institution_id,
            Connector.status == "active",
        )
        .with_for_update()
    ).scalar_one_or_none()

    if connector is None:
        raise LookupError("Connector not found.")

    # Recheck current authority against the connector's exact program scope.
    _require_role(
        fresh_access,
        institution_id,
        {"technical_operator"},
        program_id=connector.program_id,
    )

    run = ConnectorRefreshRun(
        institution_id=institution_id,
        connector_id=connector_id,
        requested_by=actor_id,
        status="queued",
    )
    session.add(run)
    session.flush()
    return run


def claim_connector_refresh(session, *, run_id):
    """Claim a queued refresh only after rechecking the requester's live access.

    This is an authorization gate, not a connector execution adapter.
    The caller must commit the returned state transition.
    """
    run = session.execute(
        select(ConnectorRefreshRun)
        .where(ConnectorRefreshRun.id == run_id)
        .with_for_update()
    ).scalar_one_or_none()

    if run is None:
        raise LookupError("Refresh run not found.")

    if run.status != "queued":
        return run

    connector = session.execute(
        select(Connector)
        .where(
            Connector.id == run.connector_id,
            Connector.institution_id == run.institution_id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    failure_code = None
    if connector is None or connector.status != "active":
        failure_code = "connector_unavailable"
    else:
        from backend.app.services.scope_service import resolve_effective_access

        current_access = resolve_effective_access(
            session,
            user_id=run.requested_by,
            institution_id=run.institution_id,
        )
        try:
            _require_role(
                current_access,
                run.institution_id,
                {"technical_operator"},
                program_id=connector.program_id,
            )
        except PermissionError:
            failure_code = "authorization_revoked"

    if failure_code:
        run.status = "cancelled"
        run.failure_code = failure_code
        run.completed_at = _now()
        session.flush()
        return run

    run.status = "running"
    run.started_at = _now()
    run.failure_code = None
    session.flush()
    return run


def create_identity_reconciliation_proposal(
    session,
    *,
    access,
    actor_id,
    institution_id,
    source_identity_id,
    candidate_identity_id,
    reason_code,
    evidence,
):
    _require_role(
        access, institution_id, {"access_administrator"}
    )

    if source_identity_id == candidate_identity_id:
        raise ValueError("The identities must be different.")

    if not re.fullmatch(r"[a-z0-9_.-]{1,100}", reason_code):
        raise ValueError("Invalid reconciliation reason code.")

    if not isinstance(evidence, dict):
        raise ValueError("Evidence must be an object.")

    # Only allow non-sensitive, bounded review metadata.
    safe_evidence = {}
    for key, value in evidence.items():
        if key not in SAFE_EVIDENCE_KEYS:
            raise ValueError("Evidence contains an unsupported field.")
        if not isinstance(value, str) or len(value) > 200:
            raise ValueError("Evidence values must be short strings.")
        safe_evidence[key] = value

    identities = session.execute(
        select(UserIdentity).where(
            UserIdentity.id.in_(
                [source_identity_id, candidate_identity_id]
            ),
            UserIdentity.status == "active",
        )
    ).scalars().all()

    if len(identities) != 2:
        raise LookupError("Identity not found.")

    granted_ids = set(
        session.execute(
            select(AccessGrant.user_id).where(
                AccessGrant.institution_id == institution_id,
                AccessGrant.user_id.in_(
                    [source_identity_id, candidate_identity_id]
                ),
                AccessGrant.status == "active",
            )
        ).scalars().all()
    )

    if granted_ids != {source_identity_id, candidate_identity_id}:
        raise LookupError("Identity not found.")

    proposal = IdentityReconciliationProposal(
        institution_id=institution_id,
        source_identity_id=source_identity_id,
        candidate_identity_id=candidate_identity_id,
        reason_code=reason_code,
        evidence=safe_evidence,
        status="pending",
        created_by=actor_id,
    )
    session.add(proposal)
    session.flush()
    return proposal


def decide_identity_reconciliation(
    session,
    *,
    access,
    actor_id,
    institution_id,
    proposal_id,
    decision,
    decision_reason,
):
    _require_role(
        access, institution_id, {"access_administrator"}
    )

    if decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be approved or rejected.")
    if not decision_reason or len(decision_reason) > 1000:
        raise ValueError("A valid decision reason is required.")

    proposal = session.execute(
        select(IdentityReconciliationProposal)
        .where(
            IdentityReconciliationProposal.id == proposal_id,
            IdentityReconciliationProposal.institution_id == institution_id,
        )
        .with_for_update()
    ).scalar_one_or_none()

    if proposal is None:
        raise LookupError("Proposal not found.")
    if proposal.status != "pending":
        raise ValueError("Proposal has already been decided.")

    proposal.status = decision
    proposal.decided_by = actor_id
    proposal.decision_reason = decision_reason
    proposal.decided_at = _now()
    session.flush()

    # Approval records a review decision only. It does not merge identities,
    # alter identity status, or create/revoke access grants.
    return proposal


def reserve_agent_run_quota(
    session, *, institution_id, agent_run_id,
    workload_key, units=1, now=None,
):
    """Reserve quota once for an AgentRun; repeated calls are idempotent."""
    from backend.app.models.agent_run import AgentRun
    from backend.app.models.agent_run_quota import AgentRunQuotaReservation

    if isinstance(units, bool) or not isinstance(units, int) or units < 1:
        raise ValueError("Units must be a positive integer.")

    now = now or _now()
    run = session.execute(
        select(AgentRun).where(
            AgentRun.id == agent_run_id,
            AgentRun.institution_id == institution_id,
        ).with_for_update()
    ).scalar_one_or_none()

    if run is None:
        raise LookupError("Agent run not found in this institution.")

    existing = session.execute(
        select(AgentRunQuotaReservation).where(
            AgentRunQuotaReservation.agent_run_id == agent_run_id
        ).with_for_update()
    ).scalar_one_or_none()

    if existing is not None:
        if existing.units != units:
            raise ValueError("Reservation already exists with different units.")
        return existing

    policy = session.execute(
        select(WorkloadQuotaPolicy).where(
            WorkloadQuotaPolicy.institution_id == institution_id,
            WorkloadQuotaPolicy.workload_key == workload_key,
            WorkloadQuotaPolicy.enabled.is_(True),
        ).with_for_update()
    ).scalar_one_or_none()

    if policy is None:
        raise PermissionError("Workload is not enabled for this institution.")

    epoch = math.floor(now.timestamp() / policy.window_seconds)
    window_start = datetime.fromtimestamp(
        epoch * policy.window_seconds, tz=timezone.utc
    )

    session.execute(
        pg_insert(WorkloadQuotaUsage).values(
            institution_id=institution_id,
            policy_id=policy.id,
            window_start=window_start,
            used_units=0,
            reserved_units=0,
        ).on_conflict_do_nothing(
            index_elements=["policy_id", "window_start"]
        )
    )

    usage = session.execute(
        select(WorkloadQuotaUsage).where(
            WorkloadQuotaUsage.institution_id == institution_id,
            WorkloadQuotaUsage.policy_id == policy.id,
            WorkloadQuotaUsage.window_start == window_start,
        ).with_for_update()
    ).scalar_one()

    if usage.used_units + usage.reserved_units + units > policy.max_units:
        raise ValueError("Institution workload quota exceeded.")

    reservation = AgentRunQuotaReservation(
        institution_id=institution_id,
        agent_run_id=agent_run_id,
        usage_id=usage.id,
        units=units,
        status="reserved",
        created_at=now,
        updated_at=now,
    )
    usage.reserved_units += units
    usage.updated_at = now
    session.add(reservation)
    session.flush()
    return reservation


def consume_agent_run_quota(session, *, agent_run_id, now=None):
    """Convert an active reservation into consumed quota exactly once."""
    from backend.app.models.agent_run_quota import AgentRunQuotaReservation

    now = now or _now()
    reservation = session.execute(
        select(AgentRunQuotaReservation).where(
            AgentRunQuotaReservation.agent_run_id == agent_run_id
        ).with_for_update()
    ).scalar_one_or_none()

    if reservation is None:
        raise LookupError("Quota reservation not found.")

    if reservation.status == "consumed":
        return reservation
    if reservation.status == "released":
        raise ValueError("Released quota cannot be consumed.")

    usage = session.execute(
        select(WorkloadQuotaUsage).where(
            WorkloadQuotaUsage.id == reservation.usage_id
        ).with_for_update()
    ).scalar_one()

    usage.reserved_units -= reservation.units
    usage.used_units += reservation.units
    usage.updated_at = now
    reservation.status = "consumed"
    reservation.updated_at = now
    session.flush()
    return reservation


def release_agent_run_quota(session, *, agent_run_id, now=None):
    """Release a reservation exactly once; consumed quota is not refundable."""
    from backend.app.models.agent_run_quota import AgentRunQuotaReservation

    now = now or _now()
    reservation = session.execute(
        select(AgentRunQuotaReservation).where(
            AgentRunQuotaReservation.agent_run_id == agent_run_id
        ).with_for_update()
    ).scalar_one_or_none()

    if reservation is None:
        return None
    if reservation.status in {"released", "consumed"}:
        return reservation

    usage = session.execute(
        select(WorkloadQuotaUsage).where(
            WorkloadQuotaUsage.id == reservation.usage_id
        ).with_for_update()
    ).scalar_one()

    usage.reserved_units -= reservation.units
    usage.updated_at = now
    reservation.status = "released"
    reservation.updated_at = now
    session.flush()
    return reservation

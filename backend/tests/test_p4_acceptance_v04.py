"""PostgreSQL Set 04 P4 acceptance verification tests (V-04.1, V-04.2, V-04.3)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.findings import Finding, FindingMembership, FindingRevision
from backend.app.models.interventions import Intervention
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.signals import Signal
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
)
from backend.app.models.teams import Team
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user
from backend.app.services.p4_outreach_adapter import P4OutreachTimeoutError
from backend.app.workers import p4_dispatch_worker


def _outreach_profile(program_id: UUID, *, enabled: bool = True, template_version: str = "v1") -> dict:
    return {
        "channel": "synthetic_outreach",
        "adapter": "synthetic_controlled",
        "approved_sender": "success-team@cohortops.example",
        "program_scope": str(program_id),
        "consent_policy": "required",
        "template_version": template_version,
        "allowed_test_destinations": ["*@cohortops.example", "synthetic:*"],
        "playbooks": {
            "cohort_recovery": {
                "title": "Cohort Recovery Outreach",
                "intervention_type": "academic_follow_up",
                "requires_consent": True,
                "follow_up_days": 5,
                "message_template": "Let's reconnect on your Data Analytics Cohort 12 coursework.",
            }
        },
        "escalation_policy": {
            "overdue_threshold_hours": 24,
            "max_active_cases_per_counselor": 10,
            "eligible_teams": ["ops-alpha", "ops-beta"],
            "auto_escalation_enabled": False,
        },
        "enabled": enabled,
    }


@pytest.fixture
def p4_v04_context(monkeypatch):
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    admin_id = uuid4()
    manager_id = uuid4()
    counselor_a_id = uuid4()
    counselor_b_id = uuid4()
    issuer = "https://p4-v04.example"

    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_V04_OUTREACH",
        "v04-synthetic-secret",
    )

    now = datetime.now(timezone.utc)
    learner_ids = [uuid4() for _ in range(4)]
    enrollment_ids = [uuid4() for _ in range(4)]
    case_ids = [uuid4() for _ in range(4)]
    finding_id = uuid4()

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="Northbridge P4 Verification",
                code=f"NBP4-{uuid4().hex[:8]}",
            )
        )
        session.flush()
        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Data Analytics",
                code=f"DA-{uuid4().hex[:8]}",
            )
        )
        session.flush()
        session.add(
            Cohort(
                id=cohort_id,
                institution_id=institution_id,
                program_id=program_id,
                name="Cohort 12",
                academic_year="2026-2027",
                code=f"C12-{uuid4().hex[:8]}",
                revision=1,
            )
        )
        session.flush()
        session.add_all([
            Team(institution_id=institution_id, program_id=program_id, id="ops-alpha", name="Ops Alpha"),
            Team(institution_id=institution_id, program_id=program_id, id="ops-beta", name="Ops Beta"),
        ])
        session.flush()
        session.add_all([
            UserIdentity(id=admin_id, issuer=issuer, subject=f"admin-{admin_id}", status="active"),
            UserIdentity(id=manager_id, issuer=issuer, subject=f"mgr-{manager_id}", status="active"),
            UserIdentity(id=counselor_a_id, issuer=issuer, subject=f"ca-{counselor_a_id}", status="active"),
            UserIdentity(id=counselor_b_id, issuer=issuer, subject=f"cb-{counselor_b_id}", status="active"),
        ])
        session.flush()
        session.add_all([
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                role="configuration_administrator",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=manager_id,
                program_id=program_id,
                role="academic_operations_manager",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=counselor_a_id,
                program_id=program_id,
                cohort_id=cohort_id,
                team_id="ops-alpha",
                role="counselor",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=counselor_b_id,
                program_id=program_id,
                cohort_id=cohort_id,
                team_id="ops-beta",
                role="counselor",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
        ])
        session.flush()

        trigger_signal_id = uuid4()
        session.add(
            Signal(
                id=trigger_signal_id,
                institution_id=institution_id,
                program_id=program_id,
                cohort_id=cohort_id,
                enrollment_id=None,
                concern="Cohort 12 missed milestones",
                measured_at=now - timedelta(hours=12),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
            )
        )
        session.flush()

        for idx, (lid, eid, cid) in enumerate(zip(learner_ids, enrollment_ids, case_ids)):
            session.add(Learner(id=lid, institution_id=institution_id))
            session.flush()
            session.add(
                Enrollment(
                    id=eid,
                    institution_id=institution_id,
                    program_id=program_id,
                    cohort_id=cohort_id,
                    learner_id=lid,
                    start_at=now - timedelta(days=30),
                )
            )
            session.flush()
            session.add(
                SupportCase(
                    id=cid,
                    institution_id=institution_id,
                    program_id=program_id,
                    enrollment_id=eid,
                    concern=f"Cohort 12 missed milestones #{idx + 1}",
                    status="assigned" if idx == 1 else "new",
                    team_id="ops-alpha" if idx == 1 else None,
                    assignee_id=str(counselor_a_id) if idx == 1 else None,
                    revision=1,
                    created_at=now - timedelta(days=1),
                    updated_at=now - timedelta(days=1),
                )
            )
            session.flush()

        # Pre-existing open follow-up on case 1 to verify non-overwrite on reassignment
        existing_followup_id = uuid4()
        session.add(
            FollowUp(
                id=existing_followup_id,
                institution_id=institution_id,
                program_id=program_id,
                case_id=case_ids[1],
                title="Prior open follow-up",
                owner_id=str(counselor_a_id),
                status="open",
                revision=1,
                due_at=now + timedelta(days=1),
                created_at=now,
                updated_at=now,
            )
        )

        session.add(
            Finding(
                id=finding_id,
                institution_id=institution_id,
                program_id=program_id,
                created_at=now,
            )
        )
        session.flush()
        session.add(
            FindingRevision(
                institution_id=institution_id,
                program_id=program_id,
                cohort_id=cohort_id,
                scope_type="cohort",
                finding_id=finding_id,
                revision=1,
                triggering_signal_id=trigger_signal_id,
                snapshot_at=now,
                evidence_links=[],
                created_at=now,
            )
        )
        session.flush()
        for eid in enrollment_ids:
            session.add(
                FindingMembership(
                    institution_id=institution_id,
                    program_id=program_id,
                    finding_id=finding_id,
                    finding_revision=1,
                    enrollment_id=eid,
                )
            )

    current_user = {"user_id": admin_id, "subject": f"admin-{admin_id}"}

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        return AuthenticatedPrincipal(
            user_id=current_user["user_id"],
            issuer=issuer,
            subject=current_user["subject"],
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)

    # Create rev 1 (disabled baseline), update to rev 2 (enabled), test, publish rev 2
    cfg = client.post(
        "/api/v1/configurations",
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "kind": "outreach",
            "content": _outreach_profile(program_id, enabled=False),
            "credential_binding": f"secret-ref:{institution_id}:v04-outreach",
        },
    ).json()
    upd = client.patch(
        f"/api/v1/configurations/{cfg['id']}/draft",
        json={
            "expected_revision": 1,
            "content": _outreach_profile(program_id, enabled=True),
            "preserve_credential_binding": True,
        },
    )
    assert upd.status_code == 200, upd.text
    client.post(f"/api/v1/configurations/{cfg['id']}/test", json={"expected_revision": 2})
    pub = client.post(f"/api/v1/configurations/{cfg['id']}/publish", json={"expected_revision": 2})
    assert pub.status_code == 200, pub.text

    ctx = {
        "factory": factory,
        "institution_id": institution_id,
        "program_id": program_id,
        "cohort_id": cohort_id,
        "admin_id": admin_id,
        "manager_id": manager_id,
        "counselor_a_id": counselor_a_id,
        "counselor_b_id": counselor_b_id,
        "enrollment_ids": enrollment_ids,
        "case_ids": case_ids,
        "finding_id": finding_id,
        "outreach_config_id": cfg["id"],
        "existing_followup_id": existing_followup_id,
        "set_user": lambda uid: current_user.update({"user_id": uid, "subject": str(uid)}),
    }
    try:
        yield client, ctx
    finally:
        app.dependency_overrides.clear()


def test_v04_1_group_approval_revision_consent_and_config_revocation(p4_v04_context):
    """V-04.1: Approve limited group actions; change case revision, consent, and config before dispatch."""
    client, ctx = p4_v04_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])
    e0, e1, e2, e3 = [str(x) for x in ctx["enrollment_ids"]]
    c0, c1, c2, c3 = [str(x) for x in ctx["case_ids"]]

    ctx["set_user"](ctx["manager_id"])
    for idx, eid in enumerate([e0, e1, e2, e3]):
        resp = client.put(
            f"/api/v1/learners/{eid}/consent",
            json={
                "institution_id": inst,
                "program_id": prog,
                "channel": "synthetic_outreach",
                "consent_status": "granted",
                "recipient_destination": f"learner{idx}@cohortops.example",
                "evidence": {"source": "consent_record"},
            },
        )
        assert resp.status_code == 200

    # Create limited group action proposal over e0, e1, e2 (3 selected targets from finding)
    draft = client.post(
        "/api/v1/proposals/capacity-actions",
        json={
            "institution_id": inst,
            "program_id": prog,
            "kind": "bulk_assignment",
            "finding_id": str(ctx["finding_id"]),
            "finding_revision": 1,
            "playbook_key": "cohort_recovery",
            "targets": [
                {
                    "enrollment_id": e0,
                    "case_id": c0,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_a_id"]),
                    "follow_up_days": 4,
                    "include_outreach": True,
                },
                {
                    "enrollment_id": e1,
                    "case_id": c1,
                    "target_team_id": "ops-beta",
                    "target_assignee_id": str(ctx["counselor_b_id"]),
                    "follow_up_days": 4,
                    "include_outreach": True,
                },
                {
                    "enrollment_id": e2,
                    "case_id": c2,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_a_id"]),
                    "follow_up_days": 4,
                    "include_outreach": True,
                },
            ],
        },
    )
    assert draft.status_code == 201, draft.text
    proposal_id = draft.json()["id"]

    # Ownership preserved prior to approval
    with ctx["factory"]() as session:
        assert session.get(SupportCase, UUID(c0)).assignee_id is None
        assert session.get(SupportCase, UUID(c1)).assignee_id == str(ctx["counselor_a_id"])

    approved = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        headers={"Idempotency-Key": f"v041-approve-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "selected_target_ids": [e0, e1, e2],
        },
    )
    assert approved.status_code == 200, approved.text
    command_id = approved.json()["command_id"]

    # Before dispatch: assigned counselor mutates case 1 revision (stale snapshot) and manager revokes e2 consent
    ctx["set_user"](ctx["counselor_a_id"])
    case1_start = client.post(
        f"/api/v1/cases/{c1}/actions",
        headers={"Idempotency-Key": f"v041-mutate-c1-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "action": "start",
            "reason": "Direct start before dispatch",
        },
    )
    assert case1_start.status_code == 200, case1_start.text
    ctx["set_user"](ctx["manager_id"])

    revoke_c2 = client.put(
        f"/api/v1/learners/{e2}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "revoked",
            "evidence": {"reason": "learner opted out"},
        },
    )
    assert revoke_c2.status_code == 200

    dispatched = client.post(
        f"/api/v1/commands/{command_id}/dispatch",
        json={"institution_id": inst, "limit": 20},
    )
    assert dispatched.status_code == 200, dispatched.text
    cmd = dispatched.json()["command"]
    by_enr = {t["enrollment_id"]: t for t in cmd["targets"]}
    assert by_enr[e0]["execution_status"] == "confirmed"
    assert by_enr[e1]["execution_status"] == "rejected_stale"
    assert by_enr[e1]["failure_code"] == "stale_case_revision"
    assert by_enr[e2]["execution_status"] == "rejected_consent"
    assert by_enr[e2]["failure_code"] == "consent_missing_or_revoked"
    assert cmd["status"] == "partial"

    # Case 1 must NOT have been reassigned because expected revision changed
    with ctx["factory"]() as session:
        assert session.get(SupportCase, UUID(c0)).assignee_id == str(ctx["counselor_a_id"])
        assert session.get(SupportCase, UUID(c1)).assignee_id == str(ctx["counselor_a_id"])

    # Also test outreach config disablement / supersession before dispatch on e3
    draft2 = client.post(
        "/api/v1/proposals/intervention-plans",
        json={
            "institution_id": inst,
            "program_id": prog,
            "case_id": c3,
            "playbook_key": "cohort_recovery",
        },
    ).json()
    approved2 = client.post(
        f"/api/v1/proposals/{draft2['id']}/approve",
        headers={"Idempotency-Key": f"v041-approve2-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "selected_target_ids": [e3],
        },
    ).json()

    ctx["set_user"](ctx["admin_id"])
    cfg_id = ctx["outreach_config_id"]
    rb = client.post(
        f"/api/v1/configurations/{cfg_id}/rollback",
        json={"expected_revision": 2, "target_revision": 1},
    )
    assert rb.status_code == 200, rb.text
    assert rb.json()["revision"] == 3
    t3 = client.post(f"/api/v1/configurations/{cfg_id}/test", json={"expected_revision": 3})
    assert t3.status_code == 200 and t3.json()["test_result"]["passed"] is True
    p3 = client.post(f"/api/v1/configurations/{cfg_id}/publish", json={"expected_revision": 3})
    assert p3.status_code == 200

    ctx["set_user"](ctx["manager_id"])
    dispatched2 = client.post(
        f"/api/v1/commands/{approved2['command_id']}/dispatch",
        json={"institution_id": inst, "limit": 10},
    )
    assert dispatched2.status_code == 200, dispatched2.text
    assert dispatched2.json()["command"]["targets"][0]["execution_status"] == "rejected_revoked"
    assert dispatched2.json()["command"]["targets"][0]["failure_code"] == "outreach_configuration_inactive"


def test_v04_2_concurrent_workers_timeout_and_reconciliation_ledger(p4_v04_context, monkeypatch):
    """V-04.2: Concurrent attempts + timeout after acceptance hold unknown state and reconcile safely."""
    client, ctx = p4_v04_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])
    e0, e1 = str(ctx["enrollment_ids"][0]), str(ctx["enrollment_ids"][1])
    c0, c1 = str(ctx["case_ids"][0]), str(ctx["case_ids"][1])

    ctx["set_user"](ctx["manager_id"])
    for idx, eid in enumerate([e0, e1]):
        client.put(
            f"/api/v1/learners/{eid}/consent",
            json={
                "institution_id": inst,
                "program_id": prog,
                "channel": "synthetic_outreach",
                "consent_status": "granted",
                "recipient_destination": f"concurrent{idx}@cohortops.example",
                "evidence": {"source": "consent_record"},
            },
        )

    draft = client.post(
        "/api/v1/proposals/intervention-plans",
        json={"institution_id": inst, "program_id": prog, "case_id": c0, "playbook_key": "cohort_recovery"},
    ).json()
    approved = client.post(
        f"/api/v1/proposals/{draft['id']}/approve",
        headers={"Idempotency-Key": f"v042-app0-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "selected_target_ids": [e0],
        },
    ).json()
    command_id = approved["command_id"]

    with ctx["factory"]() as session:
        target = session.scalar(
            select(ActionCommandTarget).where(ActionCommandTarget.command_id == UUID(command_id))
        )
        target_id = target.id

    call_count = 0
    captured_keys = []

    def timeout_after_acceptance(**kwargs):
        nonlocal call_count
        call_count += 1
        captured_keys.append(kwargs["provider_idempotency_key"])
        raise P4OutreachTimeoutError(
            "provider_timeout_after_acceptance",
            provider_correlation_id="syn-ambig-001",
        )

    monkeypatch.setattr(p4_dispatch_worker, "dispatch_to_outreach_channel", timeout_after_acceptance)

    barrier = Barrier(2)

    def run_worker(worker_label: str):
        barrier.wait(timeout=5)
        return p4_dispatch_worker.execute_single_target(
            target_id,
            session_factory=ctx["factory"],
            worker_id=worker_label,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(run_worker, "worker-1")
        f2 = pool.submit(run_worker, "worker-2")
        res1 = f1.result(timeout=15)
        res2 = f2.result(timeout=15)

    # Strict single effective call despite concurrent workers
    assert call_count == 1
    assert len(captured_keys) == 1
    assert {res1["execution_status"], res2["execution_status"]} == {"unknown_delivery", "locked_or_missing"} or (
        {res1["execution_status"], res2["execution_status"]} == {"unknown_delivery"}
    )

    # Another dispatch run must NOT retry unknown_delivery
    extra_runs = p4_dispatch_worker.dispatch_p4_command_targets(
        session_factory=ctx["factory"],
        command_id=UUID(command_id),
        limit=10,
        worker_id="worker-retry-check",
    )
    assert extra_runs == []
    assert call_count == 1

    # Outcomes separates unknown deliveries cleanly
    out_before = client.get("/api/v1/outcomes", params={"institution_id": inst, "program_id": prog}).json()
    assert out_before["unknown_deliveries_count"] == 1
    assert out_before["confirmed_outreach_count"] == 0

    # Reconcile via query_provider -> resolves to delivered
    monkeypatch.setattr(
        p4_dispatch_worker,
        "reconcile_outreach_channel",
        lambda **kwargs: {"status": "confirmed", "provider_correlation_id": "syn-ambig-001"},
    )
    idem_reconcile = f"v042-reconcile-{uuid4()}"
    reconciled = client.post(
        f"/api/v1/commands/{command_id}/targets/{target_id}/reconcile",
        headers={"Idempotency-Key": idem_reconcile},
        json={
            "institution_id": inst,
            "mode": "query_provider",
            "note": "Provider status confirmed syn-ambig-001 delivery",
        },
    )
    assert reconciled.status_code == 200, reconciled.text
    assert reconciled.json()["targets"][0]["execution_status"] == "confirmed"
    assert reconciled.json()["targets"][0]["reconciliation_outcome"] == "confirmed"

    # Idempotent replay returns identical result
    replayed = client.post(
        f"/api/v1/commands/{command_id}/targets/{target_id}/reconcile",
        headers={"Idempotency-Key": idem_reconcile},
        json={
            "institution_id": inst,
            "mode": "query_provider",
            "note": "Provider status confirmed syn-ambig-001 delivery",
        },
    )
    assert replayed.status_code == 200
    assert replayed.headers.get("Idempotency-Replayed") == "true"

    out_after = client.get("/api/v1/outcomes", params={"institution_id": inst, "program_id": prog}).json()
    assert out_after["unknown_deliveries_count"] == 0
    assert out_after["confirmed_outreach_count"] == 1

    # Verify second case reconciled via operator_decision='failed'
    draft1 = client.post(
        "/api/v1/proposals/intervention-plans",
        json={"institution_id": inst, "program_id": prog, "case_id": c1, "playbook_key": "cohort_recovery"},
    ).json()
    app1 = client.post(
        f"/api/v1/proposals/{draft1['id']}/approve",
        headers={"Idempotency-Key": f"v042-app1-{uuid4()}"},
        json={"institution_id": inst, "program_id": prog, "expected_revision": 1, "selected_target_ids": [e1]},
    ).json()
    p4_dispatch_worker.dispatch_p4_command_targets(
        session_factory=ctx["factory"],
        command_id=UUID(app1["command_id"]),
    )
    with ctx["factory"]() as session:
        t1_id = session.scalar(
            select(ActionCommandTarget.id).where(ActionCommandTarget.command_id == UUID(app1["command_id"]))
        )
    op_fail = client.post(
        f"/api/v1/commands/{app1['command_id']}/targets/{t1_id}/reconcile",
        headers={"Idempotency-Key": f"v042-opfail-{uuid4()}"},
        json={
            "institution_id": inst,
            "mode": "operator_decision",
            "resolution": "failed",
            "note": "Verified no message queued upstream",
        },
    )
    assert op_fail.status_code == 200, op_fail.text
    assert op_fail.json()["targets"][0]["execution_status"] == "failed"

    # Append-only immutability on intervention_delivery_attempts (PostgreSQL trigger)
    with ctx["factory"]() as session:
        attempt_id = session.scalar(
            select(InterventionDeliveryAttempt.id).where(
                InterventionDeliveryAttempt.command_target_id == target_id
            ).limit(1)
        )
        assert attempt_id is not None
        with pytest.raises(DBAPIError):
            session.execute(
                text("UPDATE intervention_delivery_attempts SET phase = 'tampered' WHERE id = :id"),
                {"id": attempt_id},
            )
            session.flush()
        session.rollback()
        with pytest.raises(DBAPIError):
            session.execute(
                text("DELETE FROM intervention_delivery_attempts WHERE id = :id"),
                {"id": attempt_id},
            )
            session.flush()
        session.rollback()


def test_v04_3_reassignment_and_mixed_eligibility_counts(p4_v04_context):
    """V-04.3: Reassign and dispatch controlled outreach with mixed eligibility and per-target counts."""
    client, ctx = p4_v04_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])
    e0, e1, e2 = [str(x) for x in ctx["enrollment_ids"][:3]]
    c0, c1, c2 = [str(x) for x in ctx["case_ids"][:3]]

    ctx["set_user"](ctx["manager_id"])
    # e0 granted, e1 denied (assignment only), e2 granted at approval then revoked before dispatch
    client.put(
        f"/api/v1/learners/{e0}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "granted",
            "recipient_destination": "mixed0@cohortops.example",
        },
    )
    client.put(
        f"/api/v1/learners/{e1}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "denied",
            "recipient_destination": "mixed1@cohortops.example",
        },
    )
    client.put(
        f"/api/v1/learners/{e2}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "granted",
            "recipient_destination": "mixed2@cohortops.example",
        },
    )

    draft = client.post(
        "/api/v1/proposals/capacity-actions",
        json={
            "institution_id": inst,
            "program_id": prog,
            "kind": "team_escalation",
            "finding_id": str(ctx["finding_id"]),
            "finding_revision": 1,
            "playbook_key": "cohort_recovery",
            "targets": [
                {
                    "enrollment_id": e0,
                    "case_id": c0,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_a_id"]),
                    "follow_up_title": "Initial outreach follow-up",
                    "follow_up_days": 3,
                    "include_outreach": True,
                },
                {
                    "enrollment_id": e1,
                    "case_id": c1,
                    "target_team_id": "ops-beta",
                    "target_assignee_id": str(ctx["counselor_b_id"]),
                    "follow_up_title": "Ops Beta reassignment check-in",
                    "follow_up_days": 2,
                    "include_outreach": False,
                },
                {
                    "enrollment_id": e2,
                    "case_id": c2,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_a_id"]),
                    "follow_up_days": 3,
                    "include_outreach": True,
                },
            ],
        },
    )
    assert draft.status_code == 201, draft.text
    proposal_id = draft.json()["id"]

    # Approving outreach for e1 (consent denied) must be rejected if requested
    rejected_app = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        headers={"Idempotency-Key": f"v043-bad-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "selected_target_ids": [e0, e1],
        },
    )
    # Note e1 has include_outreach=False so approving e0 + e1 + e2 succeeds cleanly!
    # Verify instead that requesting outreach on unconsented target directly rejects at approval:
    unconsented_plan = client.post(
        "/api/v1/proposals/intervention-plans",
        json={"institution_id": inst, "program_id": prog, "case_id": c1, "playbook_key": "cohort_recovery"},
    ).json()
    unconsented_approve = client.post(
        f"/api/v1/proposals/{unconsented_plan['id']}/approve",
        headers={"Idempotency-Key": f"v043-unconsented-{uuid4()}"},
        json={"institution_id": inst, "program_id": prog, "expected_revision": 1, "selected_target_ids": [e1]},
    )
    assert unconsented_approve.status_code == 422

    # Approve mixed proposal [e0 (outreach), e1 (reassign only), e2 (outreach revoked before dispatch)]
    assert rejected_app.status_code == 200  # that call only included e0 + e1; create/approve full subset on fresh draft or check!
    # Let's approve e0, e1, e2 via a second proposal so all 3 mixed cases execute together:
    draft_mix = client.post(
        "/api/v1/proposals/capacity-actions",
        json={
            "institution_id": inst,
            "program_id": prog,
            "kind": "team_escalation",
            "finding_id": str(ctx["finding_id"]),
            "finding_revision": 1,
            "playbook_key": "cohort_recovery",
            "targets": [
                {
                    "enrollment_id": e0,
                    "case_id": c0,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_a_id"]),
                    "follow_up_title": "Mixed outreach follow-up",
                    "follow_up_days": 3,
                    "include_outreach": True,
                },
                {
                    "enrollment_id": e1,
                    "case_id": c1,
                    "target_team_id": "ops-beta",
                    "target_assignee_id": str(ctx["counselor_b_id"]),
                    "follow_up_title": "Mixed reassignment follow-up",
                    "follow_up_days": 2,
                    "include_outreach": False,
                },
                {
                    "enrollment_id": e2,
                    "case_id": c2,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_a_id"]),
                    "follow_up_days": 3,
                    "include_outreach": True,
                },
            ],
        },
    ).json()
    approved = client.post(
        f"/api/v1/proposals/{draft_mix['id']}/approve",
        headers={"Idempotency-Key": f"v043-mix-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "selected_target_ids": [e0, e1, e2],
        },
    ).json()
    command_id = approved["command_id"]

    # Revoke e2 consent between approval and dispatch
    client.put(
        f"/api/v1/learners/{e2}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "revoked",
        },
    )

    dispatched = client.post(
        f"/api/v1/commands/{command_id}/dispatch",
        json={"institution_id": inst, "limit": 20},
    )
    assert dispatched.status_code == 200, dispatched.text
    cmd = dispatched.json()["command"]
    assert cmd["status"] == "partial"
    assert cmd["status_counts"] == {
        "confirmed": 2,
        "rejected_consent": 1,
    }

    # Verify durable case state, preserved prior open follow-up on c1, and audit events
    with ctx["factory"]() as session:
        prior_fu = session.get(FollowUp, ctx["existing_followup_id"])
        assert prior_fu is not None and prior_fu.status == "open"
        c1_row = session.get(SupportCase, UUID(c1))
        assert c1_row.team_id == "ops-beta"
        assert c1_row.assignee_id == str(ctx["counselor_b_id"])
        interventions_c1 = session.scalars(
            select(Intervention).where(Intervention.enrollment_id == UUID(e1))
        ).all()
        assert interventions_c1 == []

    # Verify Case Detail exposes reassigned/escalated timeline + delivery trace
    detail_c1 = client.get(f"/api/v1/cases/{c1}", params={"institution_id": inst}).json()
    assert any(ev["event_type"] == "escalated" for ev in detail_c1["events"])
    assert len(detail_c1["follow_ups"]) >= 2


def test_v04_guardrails_lease_expiry_and_approver_revocation(p4_v04_context):
    """Verify lease expiry recovery to unknown_delivery and approver grant revocation before dispatch."""
    client, ctx = p4_v04_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])
    e0, e1 = str(ctx["enrollment_ids"][0]), str(ctx["enrollment_ids"][1])
    c0, c1 = str(ctx["case_ids"][0]), str(ctx["case_ids"][1])

    ctx["set_user"](ctx["manager_id"])
    for idx, eid in enumerate([e0, e1]):
        client.put(
            f"/api/v1/learners/{eid}/consent",
            json={
                "institution_id": inst,
                "program_id": prog,
                "channel": "synthetic_outreach",
                "consent_status": "granted",
                "recipient_destination": f"lease{idx}@cohortops.example",
            },
        )

    # 1. Stale in_flight lease recovery moves target to unknown_delivery (never auto-retried)
    draft0 = client.post(
        "/api/v1/proposals/intervention-plans",
        json={"institution_id": inst, "program_id": prog, "case_id": c0, "playbook_key": "cohort_recovery"},
    ).json()
    app0 = client.post(
        f"/api/v1/proposals/{draft0['id']}/approve",
        headers={"Idempotency-Key": f"v04g-app0-{uuid4()}"},
        json={"institution_id": inst, "program_id": prog, "expected_revision": 1, "selected_target_ids": [e0]},
    ).json()

    with ctx["factory"].begin() as session:
        t0 = session.scalar(
            select(ActionCommandTarget).where(ActionCommandTarget.command_id == UUID(app0["command_id"]))
        )
        t0.execution_status = "in_flight"
        t0.lease_owner = "crashed-worker"
        t0.leased_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        t0.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        t0.attempt_count = 1
        t0_id = t0.id

    recovered = p4_dispatch_worker.dispatch_p4_command_targets(
        session_factory=ctx["factory"],
        command_id=UUID(app0["command_id"]),
    )
    assert recovered == []
    with ctx["factory"]() as session:
        refreshed = session.get(ActionCommandTarget, t0_id)
        assert refreshed.execution_status == "unknown_delivery"
        assert refreshed.failure_code == "worker_lease_expired_in_flight"
        cmd_row = session.get(ActionCommand, UUID(app0["command_id"]))
        assert cmd_row.status == "unknown_reconciliation"

    # 2. Approver access revocation before dispatch rejects execution cleanly
    draft1 = client.post(
        "/api/v1/proposals/intervention-plans",
        json={"institution_id": inst, "program_id": prog, "case_id": c1, "playbook_key": "cohort_recovery"},
    ).json()
    app1 = client.post(
        f"/api/v1/proposals/{draft1['id']}/approve",
        headers={"Idempotency-Key": f"v04g-app1-{uuid4()}"},
        json={"institution_id": inst, "program_id": prog, "expected_revision": 1, "selected_target_ids": [e1]},
    ).json()

    with ctx["factory"].begin() as session:
        grants = session.scalars(
            select(AccessGrant).where(
                AccessGrant.institution_id == ctx["institution_id"],
                AccessGrant.user_id == ctx["manager_id"],
                AccessGrant.status == "active",
            )
        ).all()
        for grant in grants:
            grant.status = "revoked"
            grant.revoked_at = datetime.now(timezone.utc)

    results = p4_dispatch_worker.dispatch_p4_command_targets(
        session_factory=ctx["factory"],
        command_id=UUID(app1["command_id"]),
    )
    assert len(results) == 1
    assert results[0]["execution_status"] == "rejected_revoked"
    assert results[0]["failure_code"] == "approver_scope_revoked"

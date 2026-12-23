"""PostgreSQL HTTP integration tests for P4 outreach configuration, capacity, consent, and outcomes."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.cases import FollowUp, SupportCase
from backend.app.models.findings import Finding, FindingMembership, FindingRevision
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.signals import Signal
from backend.app.models.teams import Team
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


def _default_outreach_content(program_id: UUID, *, enabled: bool = True) -> dict:
    return {
        "channel": "synthetic_outreach",
        "adapter": "synthetic_controlled",
        "approved_sender": "advising-ops@cohortops.example",
        "program_scope": str(program_id),
        "consent_policy": "required",
        "template_version": "p4-v1.0",
        "allowed_test_destinations": ["*@cohortops.example", "synthetic:*"],
        "playbooks": {
            "missed_milestone_check_in": {
                "title": "Missed Milestone Check-In",
                "intervention_type": "milestone_outreach",
                "requires_consent": True,
                "follow_up_days": 3,
                "message_template": "Check in regarding upcoming program milestone.",
            },
            "assignment_only_nudge": {
                "title": "Counselor Follow-Up",
                "intervention_type": "counselor_review",
                "requires_consent": False,
                "follow_up_days": 2,
                "message_template": "Schedule counselor review.",
            },
        },
        "escalation_policy": {
            "overdue_threshold_hours": 24,
            "max_active_cases_per_counselor": 5,
            "eligible_teams": ["ops-alpha", "ops-beta"],
            "auto_escalation_enabled": False,
        },
        "enabled": enabled,
    }


@pytest.fixture
def p4_api_context(monkeypatch):
    factory = get_session_factory()
    institution_id = uuid4()
    other_institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()

    admin_id = uuid4()
    manager_id = uuid4()
    counselor_id = uuid4()
    other_team_manager_id = uuid4()
    auditor_id = uuid4()

    issuer = "https://p4-api-test.example"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_P4_OUTREACH_KEY",
        "synthetic-outreach-credential",
    )

    learner_ids = [uuid4(), uuid4()]
    enrollment_ids = [uuid4(), uuid4()]
    case_ids = [uuid4(), uuid4()]
    finding_id = uuid4()
    now = datetime.now(timezone.utc)

    with factory.begin() as session:
        session.add_all([
            Institution(
                id=institution_id,
                name="P4 Test Institution",
                code=f"P4T-{uuid4().hex[:8]}",
            ),
            Institution(
                id=other_institution_id,
                name="P4 Other Institution",
                code=f"P4O-{uuid4().hex[:8]}",
            ),
        ])
        session.flush()

        session.add(
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Data Analytics P4",
                code=f"DAP4-{uuid4().hex[:8]}",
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
            UserIdentity(id=counselor_id, issuer=issuer, subject=f"csl-{counselor_id}", status="active"),
            UserIdentity(id=other_team_manager_id, issuer=issuer, subject=f"omgr-{other_team_manager_id}", status="active"),
            UserIdentity(id=auditor_id, issuer=issuer, subject=f"aud-{auditor_id}", status="active"),
        ])
        session.flush()

        session.add_all([
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                cohort_id=None,
                role="configuration_administrator",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=manager_id,
                program_id=program_id,
                cohort_id=None,
                role="academic_operations_manager",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=counselor_id,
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
                user_id=other_team_manager_id,
                program_id=program_id,
                cohort_id=cohort_id,
                team_id="ops-beta",
                role="academic_operations_manager",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=auditor_id,
                program_id=program_id,
                cohort_id=None,
                role="auditor",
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
                concern="Two consecutive missed milestones",
                measured_at=now - timedelta(hours=12),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
            )
        )
        session.flush()

        for idx, (lid, eid, cid) in enumerate(zip(learner_ids, enrollment_ids, case_ids)):
            session.add(
                Learner(
                    id=lid,
                    institution_id=institution_id,
                )
            )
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
                    concern=f"Missed milestone #{idx + 1}",
                    status="assigned" if idx == 0 else "new",
                    team_id="ops-alpha" if idx == 0 else None,
                    assignee_id=str(counselor_id) if idx == 0 else None,
                    revision=1,
                    due_at=now - timedelta(hours=30) if idx == 0 else now + timedelta(hours=24),
                    created_at=now - timedelta(hours=40),
                    updated_at=now - timedelta(hours=40),
                )
            )
            session.flush()

        # Add an overdue follow-up on case 0
        session.add(
            FollowUp(
                institution_id=institution_id,
                program_id=program_id,
                case_id=case_ids[0],
                title="Overdue counselor check-in",
                owner_id=str(counselor_id),
                status="open",
                revision=1,
                due_at=now - timedelta(hours=28),
                created_at=now - timedelta(hours=36),
                updated_at=now - timedelta(hours=36),
            )
        )

        # Create finding + revision + membership for cohort 12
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
    context = {
        "institution_id": institution_id,
        "other_institution_id": other_institution_id,
        "program_id": program_id,
        "cohort_id": cohort_id,
        "admin_id": admin_id,
        "manager_id": manager_id,
        "counselor_id": counselor_id,
        "other_team_manager_id": other_team_manager_id,
        "auditor_id": auditor_id,
        "enrollment_ids": enrollment_ids,
        "case_ids": case_ids,
        "finding_id": finding_id,
        "set_user": lambda uid: current_user.update({"user_id": uid, "subject": str(uid)}),
    }
    try:
        yield client, context
    finally:
        app.dependency_overrides.clear()


def test_outreach_config_validation_and_lifecycle(p4_api_context):
    client, ctx = p4_api_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])

    # 1. Reject non-synthetic destinations
    bad_dest = _default_outreach_content(ctx["program_id"])
    bad_dest["allowed_test_destinations"] = ["student@gmail.com"]
    resp = client.post(
        "/api/v1/configurations",
        json={"institution_id": inst, "program_id": prog, "kind": "outreach", "content": bad_dest},
    )
    assert resp.status_code == 409, resp.text

    # 2. Reject auto_escalation_enabled=True (autonomous escalation excluded in P4)
    bad_auto = _default_outreach_content(ctx["program_id"])
    bad_auto["escalation_policy"]["auto_escalation_enabled"] = True
    resp = client.post(
        "/api/v1/configurations",
        json={"institution_id": inst, "program_id": prog, "kind": "outreach", "content": bad_auto},
    )
    assert resp.status_code == 409, resp.text

    # 3. Create valid outreach configuration, test missing secret ref fails, fix draft, test, publish, rollback
    valid = _default_outreach_content(ctx["program_id"])
    missing_secret = client.post(
        "/api/v1/configurations",
        json={
            "institution_id": inst,
            "program_id": prog,
            "kind": "outreach",
            "content": valid,
            "credential_binding": f"secret-ref:{inst}:missing-outreach-key",
        },
    )
    assert missing_secret.status_code == 201, missing_secret.text
    cfg_id = missing_secret.json()["id"]

    failed_test = client.post(
        f"/api/v1/configurations/{cfg_id}/test",
        json={"expected_revision": 1},
    )
    assert failed_test.status_code == 200, failed_test.text
    assert failed_test.json()["test_result"]["passed"] is False

    # Cannot publish an untested revision
    untested_pub = client.post(
        f"/api/v1/configurations/{cfg_id}/publish",
        json={"expected_revision": 1},
    )
    assert untested_pub.status_code == 409

    # Update draft to valid configured secret ref
    updated = client.patch(
        f"/api/v1/configurations/{cfg_id}/draft",
        json={
            "expected_revision": 1,
            "content": valid,
            "credential_binding": f"secret-ref:{inst}:p4-outreach-key",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2

    passed_test = client.post(
        f"/api/v1/configurations/{cfg_id}/test",
        json={"expected_revision": 2},
    )
    assert passed_test.status_code == 200, passed_test.text
    assert passed_test.json()["test_result"]["passed"] is True
    assert passed_test.json()["test_result"]["diagnostics"]["external_send_executed"] is False

    published = client.post(
        f"/api/v1/configurations/{cfg_id}/publish",
        json={"expected_revision": 2},
    )
    assert published.status_code == 200, published.text
    assert published.json()["published_revision"] == 2

    # Rollback to rev 1 creates draft rev 3 (cannot publish without testing)
    rolled = client.post(
        f"/api/v1/configurations/{cfg_id}/rollback",
        json={"expected_revision": 2, "target_revision": 1},
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["revision"] == 3
    assert rolled.json()["status"] == "draft"

    repub_untested = client.post(
        f"/api/v1/configurations/{cfg_id}/publish",
        json={"expected_revision": 3},
    )
    assert repub_untested.status_code == 409


def test_team_capacity_and_consent_api(p4_api_context):
    client, ctx = p4_api_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])
    cohort = str(ctx["cohort_id"])
    enr_0 = str(ctx["enrollment_ids"][0])

    # Auditor can read team capacity, cannot mutate consent
    ctx["set_user"](ctx["auditor_id"])
    cap = client.get("/api/v1/team-capacity", params={"institution_id": inst, "program_id": prog, "cohort_id": cohort})
    assert cap.status_code == 200, cap.text
    cap_body = cap.json()
    assert cap_body["open_cases_total"] == 2
    assert cap_body["overdue_follow_ups_total"] == 1
    assert any(cand["reason"] == "unassigned_case" for cand in cap_body["reassignment_candidates"])
    assert cap_body["ownership_preserved_until_approval"] is True
    assert len(cap_body["eligible_owners"]) == 1
    assert cap_body["eligible_owners"][0]["user_id"] == str(ctx["counselor_id"])

    # Auditor rejected on consent write (403)
    bad_role = client.put(
        f"/api/v1/learners/{enr_0}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "granted",
            "recipient_destination": "learner1@cohortops.example",
        },
    )
    assert bad_role.status_code == 403

    # Manager can set synthetic consent, real email domain rejected (422)
    ctx["set_user"](ctx["manager_id"])
    real_email = client.put(
        f"/api/v1/learners/{enr_0}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "granted",
            "recipient_destination": "student@real-domain.org",
        },
    )
    assert real_email.status_code == 422

    ok = client.put(
        f"/api/v1/learners/{enr_0}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "granted",
            "recipient_destination": "learner1@cohortops.example",
            "evidence": {"source": "onboarding_form"},
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["consent_status"] == "granted"
    assert ok.json()["revision"] == 1

    fetched = client.get(
        f"/api/v1/learners/{enr_0}/consent",
        params={"institution_id": inst, "program_id": prog},
    )
    assert fetched.status_code == 200
    assert fetched.json()["items"][0]["recipient_destination"] == "learner1@cohortops.example"


def test_case_intervention_planning_and_outcomes_separation(p4_api_context):
    client, ctx = p4_api_context
    inst = str(ctx["institution_id"])
    prog = str(ctx["program_id"])
    enr_0 = str(ctx["enrollment_ids"][0])
    case_0 = str(ctx["case_ids"][0])

    # Publish outreach config first
    ctx["set_user"](ctx["admin_id"])
    created = client.post(
        "/api/v1/configurations",
        json={
            "institution_id": inst,
            "program_id": prog,
            "kind": "outreach",
            "content": _default_outreach_content(ctx["program_id"]),
            "credential_binding": f"secret-ref:{inst}:p4-outreach-key",
        },
    ).json()
    client.post(f"/api/v1/configurations/{created['id']}/test", json={"expected_revision": 1})
    pub = client.post(f"/api/v1/configurations/{created['id']}/publish", json={"expected_revision": 1})
    assert pub.status_code == 200

    # Counselor grants consent and drafts case-level intervention plan
    ctx["set_user"](ctx["counselor_id"])
    consent_put = client.put(
        f"/api/v1/learners/{enr_0}/consent",
        json={
            "institution_id": inst,
            "program_id": prog,
            "channel": "synthetic_outreach",
            "consent_status": "granted",
            "recipient_destination": "learner1@cohortops.example",
            "evidence": {"source": "portal_opt_in"},
        },
    )
    assert consent_put.status_code == 200, consent_put.text
    draft = client.post(
        "/api/v1/proposals/intervention-plans",
        json={
            "institution_id": inst,
            "program_id": prog,
            "case_id": case_0,
            "playbook_key": "missed_milestone_check_in",
        },
    )
    assert draft.status_code == 201, draft.text
    proposal_id = draft.json()["id"]
    assert draft.json()["kind"] == "intervention_plan"
    assert draft.json()["content"]["eligible_for_outreach"] is True

    # Approve binds ActionCommand + target
    approved = client.post(
        f"/api/v1/proposals/{proposal_id}/approve",
        headers={"Idempotency-Key": f"approve-plan-{uuid4()}"},
        json={
            "institution_id": inst,
            "program_id": prog,
            "expected_revision": 1,
            "selected_target_ids": [enr_0],
        },
    )
    assert approved.status_code == 200, approved.text
    command_id = approved.json()["command_id"]
    assert command_id is not None

    # Dispatch executes controlled outreach & records case event + follow-up + intervention
    dispatched = client.post(
        f"/api/v1/commands/{command_id}/dispatch",
        json={"institution_id": inst, "limit": 10},
    )
    assert dispatched.status_code == 200, dispatched.text
    cmd = dispatched.json()["command"]
    assert cmd["status"] == "completed"
    assert cmd["status_counts"] == {"confirmed": 1}

    # Re-dispatching is idempotent (no duplicate sends)
    redispatched = client.post(
        f"/api/v1/commands/{command_id}/dispatch",
        json={"institution_id": inst, "limit": 10},
    )
    assert redispatched.status_code == 200
    assert redispatched.json()["results"] == []
    target_after = redispatched.json()["command"]["targets"][0]
    assert target_after["attempt_count"] == 1
    assert [att["phase"] for att in target_after["attempts"]] == ["started", "confirmed"]

    # Case detail timeline reflects outreach delivery and intervention
    detail = client.get(f"/api/v1/cases/{case_0}", params={"institution_id": inst})
    assert detail.status_code == 200, detail.text
    detail_json = detail.json()
    assert len(detail_json["interventions"]) == 1
    assert detail_json["interventions"][0]["delivery_status"] == "delivered"
    assert any(ev["event_type"] == "intervention_delivered" for ev in detail_json["events"])
    assert len(detail_json["action_commands"]) == 1

    # Outcomes endpoint reports confirmed vs unknown outreach separately
    outcomes = client.get("/api/v1/outcomes", params={"institution_id": inst, "program_id": prog})
    assert outcomes.status_code == 200, outcomes.text
    assert outcomes.json()["confirmed_outreach_count"] == 1
    assert outcomes.json()["unknown_deliveries_count"] == 0


def test_p4_cross_scope_and_role_isolation(p4_api_context):
    client, ctx = p4_api_context
    inst = str(ctx["institution_id"])
    other_inst = str(ctx["other_institution_id"])
    prog = str(ctx["program_id"])
    case_0 = str(ctx["case_ids"][0])

    # Cross-institution request returns 404
    ctx["set_user"](ctx["manager_id"])
    cross = client.get("/api/v1/team-capacity", params={"institution_id": other_inst, "program_id": prog})
    assert cross.status_code == 404

    # Manager restricted to ops-beta cannot propose action on case in ops-alpha
    ctx["set_user"](ctx["other_team_manager_id"])
    draft_other_team = client.post(
        "/api/v1/proposals/capacity-actions",
        json={
            "institution_id": inst,
            "program_id": prog,
            "kind": "bulk_assignment",
            "targets": [
                {
                    "enrollment_id": str(ctx["enrollment_ids"][0]),
                    "case_id": case_0,
                    "target_team_id": "ops-alpha",
                    "target_assignee_id": str(ctx["counselor_id"]),
                    "include_outreach": False,
                }
            ],
        },
    )
    assert draft_other_team.status_code == 403

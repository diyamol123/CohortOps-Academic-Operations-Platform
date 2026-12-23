"""PostgreSQL Set 04 P5 acceptance tests (V-05.1, V-05.2, V-05.3)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.c02_controls import WorkloadQuotaPolicy
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.findings import Finding, FindingMembership, FindingRevision
from backend.app.models.idempotency import IdempotencyRecord
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
)
from backend.app.models.p5_outcomes import (
    IdpGroupMappingEvent,
    OperationalReadinessRecord,
    OutcomeWindow,
)
from backend.app.models.proposals import (
    Proposal,
    ProposalApproval,
    ProposalApprovalTarget,
)
from backend.app.models.signals import Signal
from backend.app.models.teams import Team
from backend.app.security import oidc
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user
from backend.app.workers import p3_agent_run_worker
from backend.main import app


def _model_profile(
    program_id: UUID,
    *,
    enabled: bool = True,
    capabilities=None,
    categories=None,
) -> dict:
    return {
        "provider": "gemini",
        "deployment": "gemini-2.5-flash",
        "enabled": enabled,
        "allowed_capabilities": capabilities or ["outcome_review"],
        "program_scope": str(program_id),
        "data_categories": categories
        or ["intervention_outcomes", "cohort_metrics"],
        "timeout_seconds": 10,
        "max_tool_calls": 3,
        "max_context_items": 50,
    }


def test_v05_1_outcome_denominators_exclusion_review_and_trail(monkeypatch):
    """V-05.1: 60 complete learners (44 confirmed, 27 re-engaged) + inadequate excluded + bounded outcome_review."""
    factory = get_session_factory()
    inst_id = uuid4()
    prog_da_id = uuid4()
    prog_ce_id = uuid4()
    cohort_12_id = uuid4()
    cohort_3_id = uuid4()
    admin_id = uuid4()
    manager_id = uuid4()
    issuer = f"https://v051-{uuid4().hex[:6]}.example"
    now = datetime.now(timezone.utc)
    win_start = now - timedelta(days=21)
    win_end = now - timedelta(days=1)

    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{inst_id.hex.upper()}_P5_GEMINI",
        "synthetic-gemini-cred-v051",
    )

    connector_id = uuid4()
    signal_id = uuid4()
    finding_id = uuid4()
    proposal_id = uuid4()
    approval_id = uuid4()
    command_id = uuid4()

    trail_enrollment_id = None
    trail_case_id = None
    trail_intervention_id = None
    complete_obs_ids = []

    with factory.begin() as session:
        session.add(
            Institution(
                id=inst_id,
                name="Northbridge P5 V051",
                code=f"NBP51-{uuid4().hex[:8]}",
            )
        )
        session.flush()
        session.add_all([
            Program(
                id=prog_da_id,
                institution_id=inst_id,
                name="Data Analytics",
                code=f"DA-{uuid4().hex[:6]}",
            ),
            Program(
                id=prog_ce_id,
                institution_id=inst_id,
                name="Cloud Engineering",
                code=f"CE-{uuid4().hex[:6]}",
            ),
        ])
        session.flush()
        session.add_all([
            Cohort(
                id=cohort_12_id,
                institution_id=inst_id,
                program_id=prog_da_id,
                name="Cohort 12",
                academic_year="2026-2027",
                code=f"C12-{uuid4().hex[:6]}",
                revision=1,
            ),
            Cohort(
                id=cohort_3_id,
                institution_id=inst_id,
                program_id=prog_ce_id,
                name="Cohort 3",
                academic_year="2026-2027",
                code=f"C3-{uuid4().hex[:6]}",
                revision=1,
            ),
        ])
        session.flush()
        session.add_all([
            Team(institution_id=inst_id, program_id=prog_da_id, id="ops-alpha", name="Ops Alpha"),
            Team(institution_id=inst_id, program_id=prog_ce_id, id="ops-cloud", name="Ops Cloud"),
        ])
        session.flush()
        session.add_all([
            UserIdentity(id=admin_id, issuer=issuer, subject=f"admin-{admin_id}", status="active"),
            UserIdentity(id=manager_id, issuer=issuer, subject=f"mgr-{manager_id}", status="active"),
        ])
        session.flush()
        session.add_all([
            AccessGrant(
                institution_id=inst_id,
                user_id=admin_id,
                program_id=prog_da_id,
                role="configuration_administrator",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=inst_id,
                user_id=manager_id,
                program_id=None,
                role="academic_operations_manager",
                granted_by=admin_id,
                status="active",
                revision=1,
            ),
            WorkloadQuotaPolicy(
                institution_id=inst_id,
                workload_key="p5_outcome_review",
                enabled=True,
                window_seconds=3600,
                max_units=50,
            ),
        ])
        session.flush()

        # Connector, Signal, Finding, Proposal, Approval, ActionCommand scaffold for Cohort 12
        session.add(
            Connector(
                id=connector_id,
                institution_id=inst_id,
                program_id=prog_da_id,
                connector_key=f"lms-{uuid4().hex[:6]}",
                name="Canvas LMS",
                status="active",
                revision=1,
            )
        )
        session.add(
            Signal(
                id=signal_id,
                institution_id=inst_id,
                program_id=prog_da_id,
                cohort_id=cohort_12_id,
                enrollment_id=None,
                concern="missing_milestones",
                measured_at=now - timedelta(days=25),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
            )
        )
        session.flush()
        session.add(Finding(id=finding_id, institution_id=inst_id, program_id=prog_da_id, created_at=now - timedelta(days=24)))
        session.flush()
        session.add(
            FindingRevision(
                institution_id=inst_id,
                program_id=prog_da_id,
                finding_id=finding_id,
                revision=1,
                scope_type="cohort",
                cohort_id=cohort_12_id,
                triggering_signal_id=signal_id,
                snapshot_at=now - timedelta(days=24),
                evidence_links=[],
                created_at=now - timedelta(days=24),
            )
        )
        session.flush()
        session.add(
            Proposal(
                id=proposal_id,
                institution_id=inst_id,
                program_id=prog_da_id,
                kind="intervention_plan",
                revision=1,
                status="approved",
                content={"playbook_key": "cohort_recovery"},
                content_hash="a" * 64,
                finding_id=finding_id,
                finding_revision=1,
                configuration_revision=1,
                created_by=manager_id,
            )
        )
        session.flush()
        session.add(
            ProposalApproval(
                id=approval_id,
                institution_id=inst_id,
                program_id=prog_da_id,
                proposal_id=proposal_id,
                proposal_revision=1,
                proposal_content={"playbook_key": "cohort_recovery"},
                content_hash="a" * 64,
                finding_id=finding_id,
                finding_revision=1,
                configuration_revision=1,
                approver_id=manager_id,
                approved_at=now - timedelta(days=22),
                correlation_id=uuid4(),
            )
        )
        session.flush()
        session.add(
            ActionCommand(
                id=command_id,
                institution_id=inst_id,
                program_id=prog_da_id,
                approval_id=approval_id,
                proposal_id=proposal_id,
                proposal_revision=1,
                command_key=f"cmd-v051-{uuid4().hex[:8]}",
                command_type="intervention_outreach",
                status="completed",
                content_hash="a" * 64,
                playbook_key="cohort_recovery",
                channel="synthetic_outreach",
                template_version="v1",
                created_by=manager_id,
                correlation_id=uuid4(),
            )
        )
        session.flush()

        # 60 complete-coverage learners in Data Analytics Cohort 12:
        # 44 delivered contacts, 16 pending/cancelled/failed; 27 observed re-engagements (27 responses)
        for idx in range(60):
            lid = uuid4()
            eid = uuid4()
            session.add(Learner(id=lid, institution_id=inst_id, status="active"))
            session.flush()
            session.add(
                Enrollment(
                    id=eid,
                    institution_id=inst_id,
                    learner_id=lid,
                    program_id=prog_da_id,
                    cohort_id=cohort_12_id,
                    status="active",
                    start_at=now - timedelta(days=60),
                )
            )
            session.flush()
            session.add(
                FindingMembership(
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    finding_id=finding_id,
                    finding_revision=1,
                    enrollment_id=eid,
                )
            )
            session.flush()
            session.add(
                ProposalApprovalTarget(
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    approval_id=approval_id,
                    enrollment_id=eid,
                    finding_id=finding_id,
                    finding_revision=1,
                )
            )
            session.flush()

            case_id = None
            if idx == 0:
                trail_enrollment_id = eid
                case_id = uuid4()
                trail_case_id = case_id
                session.add(
                    SupportCase(
                        id=case_id,
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        enrollment_id=eid,
                        concern="missing_milestones",
                        status="in_progress",
                        team_id="ops-alpha",
                        revision=2,
                    )
                )
                session.flush()
                session.add_all([
                    CaseEvent(
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        case_id=case_id,
                        revision=1,
                        event_type="case_created",
                        to_status="new",
                        actor_id=str(manager_id),
                        occurred_at=now - timedelta(days=23),
                    ),
                    CaseEvent(
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        case_id=case_id,
                        revision=2,
                        event_type="intervention_dispatched",
                        from_status="new",
                        to_status="in_progress",
                        actor_id=str(manager_id),
                        occurred_at=now - timedelta(days=20),
                    ),
                ])
                session.add(
                    FollowUp(
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        case_id=case_id,
                        title="Check post-outreach milestone submission",
                        status="completed",
                        revision=1,
                    )
                )
                le_id = uuid4()
                session.add(
                    LearningEvent(
                        id=le_id,
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        connector_id=connector_id,
                        enrollment_id=eid,
                        external_event_id=f"ext-ev-trail-{idx}",
                        latest_revision=2,
                    )
                )
                session.flush()
                session.add_all([
                    LearningEventRevision(
                        institution_id=inst_id,
                        learning_event_id=le_id,
                        revision=1,
                        kind="attendance",
                        occurred_at=now - timedelta(days=25),
                        attendance_rate=40,
                        missed_submissions=3,
                    ),
                    LearningEventRevision(
                        institution_id=inst_id,
                        learning_event_id=le_id,
                        revision=2,
                        kind="attendance",
                        occurred_at=now - timedelta(days=5),
                        attendance_rate=95,
                        missed_submissions=0,
                    ),
                ])

            delivery_status = "delivered" if idx < 44 else "cancelled"
            iv_id = uuid4()
            if idx == 0:
                trail_intervention_id = iv_id
            session.add(
                Intervention(
                    id=iv_id,
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    approval_id=approval_id,
                    enrollment_id=eid,
                    case_id=case_id,
                    intervention_type="academic_follow_up",
                    consent_status="granted",
                    delivery_status=delivery_status,
                    provider_correlation_id=f"corr-{idx}" if idx < 44 else None,
                    delivered_at=now - timedelta(days=19) if idx < 44 else None,
                )
            )
            session.flush()

            if idx == 0:
                tgt_id = uuid4()
                session.add(
                    ActionCommandTarget(
                        id=tgt_id,
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        command_id=command_id,
                        approval_id=approval_id,
                        enrollment_id=eid,
                        case_id=case_id,
                        execution_status="confirmed",
                        attempt_count=1,
                        provider_idempotency_key=f"pid-{idx}",
                        provider_correlation_id="corr-0",
                        intervention_id=iv_id,
                        executed_at=now - timedelta(days=19),
                    )
                )
                session.flush()
                session.add(
                    InterventionDeliveryAttempt(
                        institution_id=inst_id,
                        program_id=prog_da_id,
                        command_id=command_id,
                        command_target_id=tgt_id,
                        intervention_id=iv_id,
                        attempt_number=1,
                        phase="confirmed",
                        provider_idempotency_key=f"pid-{idx}",
                        provider_correlation_id="corr-0",
                        safe_detail={"status": "delivered"},
                        correlation_id=uuid4(),
                    )
                )

            reengaged = idx < 27
            obs_id = uuid4()
            complete_obs_ids.append(obs_id)
            session.add(
                OutcomeObservation(
                    id=obs_id,
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    intervention_id=iv_id,
                    observation_type="re_engagement",
                    window_start=win_start,
                    window_end=win_end,
                    coverage_status="complete",
                    eligible_event_count=1,
                    qualifying_event_count=1 if reengaged else 0,
                    measured_value={
                        "reengaged": reengaged,
                        "responded": reengaged,
                    },
                    evidence={"source": "lms_activity_window"},
                    observed_at=now - timedelta(days=2),
                )
            )

        # 5 additional inadequate-coverage observations inside Data Analytics (MUST BE EXCLUDED)
        for j in range(5):
            lid = uuid4()
            eid = uuid4()
            session.add(Learner(id=lid, institution_id=inst_id, status="active"))
            session.flush()
            session.add(
                Enrollment(
                    id=eid,
                    institution_id=inst_id,
                    learner_id=lid,
                    program_id=prog_da_id,
                    cohort_id=cohort_12_id,
                    status="active",
                    start_at=now - timedelta(days=60),
                )
            )
            session.flush()
            session.add(
                FindingMembership(
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    finding_id=finding_id,
                    finding_revision=1,
                    enrollment_id=eid,
                )
            )
            session.flush()
            session.add(
                ProposalApprovalTarget(
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    approval_id=approval_id,
                    enrollment_id=eid,
                    finding_id=finding_id,
                    finding_revision=1,
                )
            )
            session.flush()
            iv_id = uuid4()
            session.add(
                Intervention(
                    id=iv_id,
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    approval_id=approval_id,
                    enrollment_id=eid,
                    intervention_type="academic_follow_up",
                    consent_status="granted",
                    delivery_status="cancelled",
                )
            )
            session.flush()
            cov = ["partial", "incomplete", "unknown", "partial", "incomplete"][j]
            session.add(
                OutcomeObservation(
                    institution_id=inst_id,
                    program_id=prog_da_id,
                    intervention_id=iv_id,
                    observation_type="re_engagement",
                    window_start=win_start,
                    window_end=win_end,
                    coverage_status=cov,
                    eligible_event_count=1,
                    qualifying_event_count=1,
                    measured_value={"reengaged": True, "responded": True},
                    evidence={"gap": cov},
                )
            )

        # Cross-program comparison data in Cloud Engineering (1 unknown delivery + 1 delivered + complete obs)
        ce_sig = uuid4()
        ce_fnd = uuid4()
        ce_prop = uuid4()
        ce_app = uuid4()
        session.add(
            Signal(
                id=ce_sig,
                institution_id=inst_id,
                program_id=prog_ce_id,
                cohort_id=cohort_3_id,
                enrollment_id=None,
                concern="missing_milestones",
                measured_at=now - timedelta(days=20),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
            )
        )
        session.flush()
        session.add(Finding(id=ce_fnd, institution_id=inst_id, program_id=prog_ce_id, created_at=now - timedelta(days=20)))
        session.flush()
        session.add(
            FindingRevision(
                institution_id=inst_id,
                program_id=prog_ce_id,
                finding_id=ce_fnd,
                revision=1,
                scope_type="cohort",
                cohort_id=cohort_3_id,
                triggering_signal_id=ce_sig,
                snapshot_at=now - timedelta(days=20),
                evidence_links=[],
                created_at=now - timedelta(days=20),
            )
        )
        session.flush()
        session.add(
            Proposal(
                id=ce_prop,
                institution_id=inst_id,
                program_id=prog_ce_id,
                kind="intervention_plan",
                revision=1,
                status="approved",
                content={},
                content_hash="b" * 64,
                finding_id=ce_fnd,
                finding_revision=1,
                configuration_revision=1,
                created_by=manager_id,
            )
        )
        session.flush()
        session.add(
            ProposalApproval(
                id=ce_app,
                institution_id=inst_id,
                program_id=prog_ce_id,
                proposal_id=ce_prop,
                proposal_revision=1,
                proposal_content={},
                content_hash="b" * 64,
                finding_id=ce_fnd,
                finding_revision=1,
                configuration_revision=1,
                approver_id=manager_id,
                correlation_id=uuid4(),
            )
        )
        session.flush()
        for k, dstatus in enumerate(["unknown", "delivered"]):
            lid = uuid4()
            eid = uuid4()
            session.add(Learner(id=lid, institution_id=inst_id, status="active"))
            session.flush()
            session.add(
                Enrollment(
                    id=eid,
                    institution_id=inst_id,
                    learner_id=lid,
                    program_id=prog_ce_id,
                    cohort_id=cohort_3_id,
                    status="active",
                    start_at=now - timedelta(days=50),
                )
            )
            session.flush()
            session.add(
                FindingMembership(
                    institution_id=inst_id,
                    program_id=prog_ce_id,
                    finding_id=ce_fnd,
                    finding_revision=1,
                    enrollment_id=eid,
                )
            )
            session.flush()
            session.add(
                ProposalApprovalTarget(
                    institution_id=inst_id,
                    program_id=prog_ce_id,
                    approval_id=ce_app,
                    enrollment_id=eid,
                    finding_id=ce_fnd,
                    finding_revision=1,
                )
            )
            session.flush()
            iv_id = uuid4()
            session.add(
                Intervention(
                    id=iv_id,
                    institution_id=inst_id,
                    program_id=prog_ce_id,
                    approval_id=ce_app,
                    enrollment_id=eid,
                    intervention_type="academic_follow_up",
                    consent_status="granted",
                    delivery_status=dstatus,
                    provider_correlation_id=f"ce-corr-{k}",
                )
            )
            session.flush()
            if dstatus == "delivered":
                session.add(
                    OutcomeObservation(
                        institution_id=inst_id,
                        program_id=prog_ce_id,
                        intervention_id=iv_id,
                        observation_type="re_engagement",
                        window_start=win_start,
                        window_end=win_end,
                        coverage_status="complete",
                        eligible_event_count=1,
                        qualifying_event_count=1,
                        measured_value={"reengaged": True, "responded": True},
                    )
                )

    current_user = {"user_id": manager_id, "subject": f"mgr-{manager_id}"}

    def override_db():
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

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)

    try:
        # 1. V-05.1 Data Analytics Cohort 12 exact denominator and exclusion verification
        da_out = client.get(
            "/api/v1/outcomes",
            params={
                "institution_id": str(inst_id),
                "program_id": str(prog_da_id),
                "cohort_id": str(cohort_12_id),
            },
        )
        assert da_out.status_code == 200, da_out.text
        da_json = da_out.json()
        assert da_json["complete_coverage_learners"] == 60
        assert da_json["confirmed_contacts_count"] == 44
        assert da_json["observed_reengagements_count"] == 27
        assert da_json["response_count"] == 27
        assert da_json["inadequate_coverage_count"] == 5
        assert da_json["inadequate_coverage_excluded"] is True
        assert len(da_json["inadequate_coverage_items"]) == 5
        assert da_json["causal_claim_prohibited"] is True
        assert da_json["unknown_deliveries_count"] == 0

        # Institution cross-program aggregate keeps unknown delivery separate cleanly
        inst_out = client.get(
            "/api/v1/outcomes",
            params={"institution_id": str(inst_id)},
        )
        assert inst_out.status_code == 200, inst_out.text
        inst_json = inst_out.json()
        assert len(inst_json["cross_program_summary"]) == 2
        assert inst_json["unknown_deliveries_count"] == 1
        assert inst_json["confirmed_contacts_count"] == 45
        assert inst_json["complete_coverage_learners"] == 61
        assert inst_json["observed_reengagements_count"] == 28

        # 2. Connected end-to-end lifecycle trail
        trail = client.get(
            "/api/v1/outcomes/trail",
            params={
                "institution_id": str(inst_id),
                "case_id": str(trail_case_id),
            },
        )
        assert trail.status_code == 200, trail.text
        tjson = trail.json()
        assert tjson["enrollment"]["id"] == str(trail_enrollment_id)
        assert len(tjson["findings"]) == 1
        assert len(tjson["signals"]) == 1
        assert len(tjson["cases"]) == 1
        assert len(tjson["case_events"]) == 2
        assert len(tjson["follow_ups"]) == 1
        assert len(tjson["approvals"]) == 1
        assert len(tjson["commands"]) == 1
        assert len(tjson["delivery_targets"]) == 1
        assert len(tjson["delivery_attempts"]) == 1
        assert len(tjson["interventions"]) == 1
        assert tjson["interventions"][0]["id"] == str(trail_intervention_id)
        assert len(tjson["outcome_observations"]) == 1
        assert len(tjson["learning_activity"]) == 2

        # 3. Observation window create -> close -> AI-disabled fallback preserves deterministic metrics
        win_res = client.post(
            "/api/v1/outcome-windows",
            json={
                "institution_id": str(inst_id),
                "program_id": str(prog_da_id),
                "cohort_id": str(cohort_12_id),
                "title": "Cohort 12 Post-Outreach Review",
                "qualifying_activity_definition": {"attendance_rate_min": 75},
                "window_start": win_start.isoformat(),
                "window_end": win_end.isoformat(),
            },
        )
        assert win_res.status_code == 201, win_res.text
        window_id = win_res.json()["id"]

        closed = client.post(
            f"/api/v1/outcome-windows/{window_id}/close",
            json={"institution_id": str(inst_id), "expected_revision": 1},
        )
        assert closed.status_code == 200, closed.text
        closed_json = closed.json()
        assert closed_json["status"] == "closed"
        assert closed_json["auto_triggered_review"]["status"] == "fallback"
        assert closed_json["auto_triggered_review"]["trace_visible"] is False
        assert "failure_code" not in closed_json["auto_triggered_review"]
        assert "configuration_id" not in closed_json["auto_triggered_review"]

        rev_disabled = client.post(
            f"/api/v1/outcome-windows/{window_id}/review",
            json={"institution_id": str(inst_id)},
        )
        assert rev_disabled.status_code == 201, rev_disabled.text
        rdis_json = rev_disabled.json()
        assert rdis_json["agent_run"]["id"] == closed_json["auto_triggered_review"]["id"]
        assert rdis_json["agent_run"]["status"] == "fallback"
        assert rdis_json["agent_run"]["trace_visible"] is False
        assert "failure_code" not in rdis_json["agent_run"]
        assert rdis_json["metrics_preserved"] is True
        assert rdis_json["deterministic_metrics"]["complete_coverage_learners"] == 60
        assert rdis_json["deterministic_metrics"]["confirmed_contacts_count"] == 44
        assert rdis_json["deterministic_metrics"]["observed_reengagements_count"] == 27

        # Non-operator manager cannot see restricted failure_code in reviews list; operator/admin can
        mgr_reviews = client.get(
            "/api/v1/outcomes/reviews",
            params={"institution_id": str(inst_id), "program_id": str(prog_da_id)},
        )
        assert mgr_reviews.status_code == 200
        assert "failure_code" not in mgr_reviews.json()["items"][0]

        current_user.update({"user_id": admin_id, "subject": f"admin-{admin_id}"})
        adm_reviews = client.get(
            "/api/v1/outcomes/reviews",
            params={"institution_id": str(inst_id), "program_id": str(prog_da_id)},
        )
        assert adm_reviews.status_code == 200
        assert adm_reviews.json()["items"][0]["failure_code"] == "model_profile_unavailable"

        # 4. Validated bounded outcome_review + causal claim rejection + out-of-scope rejection
        cfg = client.post(
            "/api/v1/configurations",
            json={
                "institution_id": str(inst_id),
                "program_id": str(prog_da_id),
                "kind": "model",
                "content": _model_profile(prog_da_id, enabled=True),
                "credential_binding": f"secret-ref:{inst_id}:P5_GEMINI",
            },
        )
        assert cfg.status_code == 201, cfg.text
        cfg_id = cfg.json()["id"]
        assert client.post(f"/api/v1/configurations/{cfg_id}/test", json={"expected_revision": 1}).status_code == 200
        assert client.post(
            f"/api/v1/configurations/{cfg_id}/provider-approval",
            json={"expected_revision": 1},
        ).status_code == 200
        assert client.post(
            f"/api/v1/configurations/{cfg_id}/publish",
            json={"expected_revision": 1},
        ).status_code == 200

        current_user.update({"user_id": manager_id, "subject": f"mgr-{manager_id}"})

        # Create second closed window to exercise auto-triggered + validated mocked provider run
        w2 = client.post(
            "/api/v1/outcome-windows",
            json={
                "institution_id": str(inst_id),
                "program_id": str(prog_da_id),
                "cohort_id": str(cohort_12_id),
                "title": "Cohort 12 Mocked AI Outcome Review",
                "qualifying_activity_definition": {"attendance_rate_min": 75},
                "window_start": win_start.isoformat(),
                "window_end": win_end.isoformat(),
            },
        ).json()
        close_w2 = client.post(
            f"/api/v1/outcome-windows/{w2['id']}/close",
            json={"institution_id": str(inst_id), "expected_revision": 1},
        ).json()
        assert close_w2["auto_triggered_review"]["status"] == "queued"

        monkeypatch.setattr(
            p3_agent_run_worker,
            "generate_p3_explanation",
            lambda **kwargs: {
                "summary": "In this observation window, 44 confirmed contacts and 27 observed re-engagements were recorded across 60 complete-coverage learners; 5 inadequate-coverage records were excluded.",
                "reasons": [
                    "Declared complete-coverage denominator is 60.",
                    "44 confirmed contacts and 27 observed re-engagements occurred.",
                ],
                "confidence_note": "Observational only; does not prove causal impact.",
                "citations": [
                    {"source_type": "outcome_window", "source_id": w2["id"], "revision": 2},
                    {
                        "source_type": "outcome_observation",
                        "source_id": kwargs["facts"]["sampled_observations"][0]["observation_id"],
                        "revision": None,
                    },
                ],
            },
        )
        rev_valid = client.post(
            f"/api/v1/outcome-windows/{w2['id']}/review",
            json={"institution_id": str(inst_id), "configuration_id": cfg_id},
        )
        assert rev_valid.status_code == 201, rev_valid.text
        run_valid_id = rev_valid.json()["agent_run"]["id"]
        assert run_valid_id == close_w2["auto_triggered_review"]["id"]
        exec_status = p3_agent_run_worker.execute_agent_run(run_valid_id, session_factory=factory)
        with factory() as session:
            vrun = session.get(AgentRun, UUID(run_valid_id))
            assert exec_status == "validated", f"failure_code={vrun.failure_code}"
            assert session.get(OutcomeWindow, UUID(w2["id"])).status == "reviewed"

        # Verify causal claim rejection falls back cleanly (window 3)
        w3 = client.post(
            "/api/v1/outcome-windows",
            json={
                "institution_id": str(inst_id),
                "program_id": str(prog_da_id),
                "cohort_id": str(cohort_12_id),
                "title": "Cohort 12 Causal Rejection Check",
                "qualifying_activity_definition": {},
                "window_start": win_start.isoformat(),
                "window_end": win_end.isoformat(),
            },
        ).json()
        close_w3 = client.post(
            f"/api/v1/outcome-windows/{w3['id']}/close",
            json={"institution_id": str(inst_id), "expected_revision": 1},
        ).json()
        causal_run_id = close_w3["auto_triggered_review"]["id"]
        monkeypatch.setattr(
            p3_agent_run_worker,
            "generate_p3_explanation",
            lambda **kwargs: {
                "summary": "The outreach directly caused the improvement in 27 learners.",
                "reasons": ["Outreach proves causal impact on learner outcomes."],
                "confidence_note": "Causal link established.",
                "citations": [
                    {"source_type": "outcome_window", "source_id": w3["id"], "revision": 2},
                ],
            },
        )
        assert p3_agent_run_worker.execute_agent_run(causal_run_id, session_factory=factory) == "fallback"
        with factory() as session:
            crun = session.get(AgentRun, UUID(causal_run_id))
            assert crun.status == "fallback"
            assert crun.failure_code == "causal_claim_not_allowed"
            assert session.scalar(select(AgentRunResult.id).where(AgentRunResult.agent_run_id == UUID(causal_run_id))) is None

        # Verify fabricated / out-of-scope citation falls back safely for outcome_review (window 4)
        w4 = client.post(
            "/api/v1/outcome-windows",
            json={
                "institution_id": str(inst_id),
                "program_id": str(prog_da_id),
                "cohort_id": str(cohort_12_id),
                "title": "Cohort 12 Unsupported Citation Check",
                "qualifying_activity_definition": {},
                "window_start": win_start.isoformat(),
                "window_end": win_end.isoformat(),
            },
        ).json()
        close_w4 = client.post(
            f"/api/v1/outcome-windows/{w4['id']}/close",
            json={"institution_id": str(inst_id), "expected_revision": 1},
        ).json()
        bad_cite_run_id = close_w4["auto_triggered_review"]["id"]
        fake_uuid = str(uuid4())
        monkeypatch.setattr(
            p3_agent_run_worker,
            "generate_p3_explanation",
            lambda **kwargs: {
                "summary": f"Cohort metrics compared against unsupported reference {fake_uuid}.",
                "reasons": ["Cited record outside authorized window context."],
                "confidence_note": "Observational only.",
                "citations": [
                    {"source_type": "outcome_observation", "source_id": fake_uuid, "revision": None},
                ],
            },
        )
        assert p3_agent_run_worker.execute_agent_run(bad_cite_run_id, session_factory=factory) == "fallback"
        with factory() as session:
            brun = session.get(AgentRun, UUID(bad_cite_run_id))
            assert brun.status == "fallback"
            assert brun.failure_code == "unsupported_or_out_of_scope_citation"
            assert session.scalar(select(AgentRunResult.id).where(AgentRunResult.agent_run_id == UUID(bad_cite_run_id))) is None

        # Deterministic metrics remain intact after fallback rejections
        out_final = client.get(
            "/api/v1/outcomes",
            params={"institution_id": str(inst_id), "program_id": str(prog_da_id), "cohort_id": str(cohort_12_id)},
        )
        assert out_final.status_code == 200
        assert out_final.json()["complete_coverage_learners"] == 60
        assert out_final.json()["confirmed_contacts_count"] == 44
        assert out_final.json()["observed_reengagements_count"] == 27

    finally:
        app.dependency_overrides.clear()


def test_v05_2_sso_group_mapping_cross_program_export_and_revocation(monkeypatch):
    """V-05.2 & AD-01: Real RS256 OIDC + IdP groups -> cross-program export -> immediate revocation."""
    factory = get_session_factory()
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    issuer = f"https://sso-{uuid4().hex[:6]}.example"
    audience = "cohortops-frontend"
    jwks_url = f"{issuer}/.well-known/jwks.json"

    monkeypatch.setenv("OIDC_ISSUER", issuer)
    monkeypatch.setenv("OIDC_AUDIENCE", audience)
    monkeypatch.setenv("OIDC_JWKS_URL", jwks_url)
    monkeypatch.setattr(
        oidc,
        "_get_jwks_client",
        lambda url: SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=public_key)
        ),
    )

    inst_id = uuid4()
    prog_da_id = uuid4()
    prog_ce_id = uuid4()
    cohort_da_id = uuid4()
    cohort_ce_id = uuid4()
    access_admin_id = uuid4()
    sso_user_id = uuid4()
    sso_sub = f"sso-user-{uuid4().hex[:8]}"
    admin_sub = f"acc-admin-{uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)

    def make_jwt(sub: str, groups: list[str] | None = None) -> dict[str, str]:
        claims = {
            "iss": issuer,
            "aud": audience,
            "sub": sub,
            "iat": now,
            "exp": now + timedelta(minutes=15),
        }
        if groups is not None:
            claims["groups"] = groups
        token = jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "v052"})
        return {"Authorization": f"Bearer {token}"}

    with factory.begin() as session:
        session.add(Institution(id=inst_id, name="Northbridge V052", code=f"NB52-{uuid4().hex[:8]}"))
        session.flush()
        session.add_all([
            Program(id=prog_da_id, institution_id=inst_id, name="=DataAnalytics", code=f"DA-{uuid4().hex[:6]}"),
            Program(id=prog_ce_id, institution_id=inst_id, name="Cloud Engineering", code=f"CE-{uuid4().hex[:6]}"),
        ])
        session.flush()
        session.add_all([
            Cohort(id=cohort_da_id, institution_id=inst_id, program_id=prog_da_id, name="Cohort 12", academic_year="2026-2027", code=f"C12-{uuid4().hex[:6]}"),
            Cohort(id=cohort_ce_id, institution_id=inst_id, program_id=prog_ce_id, name="Cohort 3", academic_year="2026-2027", code=f"C3-{uuid4().hex[:6]}"),
        ])
        session.flush()
        session.add_all([
            Team(institution_id=inst_id, program_id=prog_da_id, id="ops-alpha", name="Ops Alpha", status="active"),
            Team(institution_id=inst_id, program_id=prog_da_id, id="ops-beta", name="Ops Beta", status="active"),
        ])
        session.flush()
        session.add_all([
            UserIdentity(id=access_admin_id, issuer=issuer, subject=admin_sub, status="active"),
            UserIdentity(id=sso_user_id, issuer=issuer, subject=sso_sub, status="active"),
        ])
        session.flush()
        session.add(
            AccessGrant(
                institution_id=inst_id,
                user_id=access_admin_id,
                role="access_administrator",
                granted_by=access_admin_id,
                status="active",
                revision=1,
            )
        )
        session.flush()

        alpha_case_id = uuid4()
        beta_case_id = uuid4()
        for prog_id, cohort_id in [(prog_da_id, cohort_da_id), (prog_ce_id, cohort_ce_id)]:
            lid, eid, sigid, fndid, pid, aid, ivid = uuid4(), uuid4(), uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
            session.add(Learner(id=lid, institution_id=inst_id, status="active"))
            session.flush()
            session.add(Enrollment(id=eid, institution_id=inst_id, learner_id=lid, program_id=prog_id, cohort_id=cohort_id, status="active", start_at=now - timedelta(days=30)))
            session.flush()
            if prog_id == prog_da_id:
                lid2, eid2 = uuid4(), uuid4()
                session.add(Learner(id=lid2, institution_id=inst_id, status="active"))
                session.flush()
                session.add(Enrollment(id=eid2, institution_id=inst_id, learner_id=lid2, program_id=prog_da_id, cohort_id=cohort_da_id, status="active", start_at=now - timedelta(days=30)))
                session.flush()
                session.add_all([
                    SupportCase(id=alpha_case_id, institution_id=inst_id, program_id=prog_da_id, enrollment_id=eid, concern="attendance", status="assigned", team_id="ops-alpha", revision=1),
                    SupportCase(id=beta_case_id, institution_id=inst_id, program_id=prog_da_id, enrollment_id=eid2, concern="attendance", status="assigned", team_id="ops-beta", revision=1),
                ])
                session.flush()
            session.add(Signal(id=sigid, institution_id=inst_id, program_id=prog_id, cohort_id=cohort_id, enrollment_id=None, concern="missing_milestones", measured_at=now - timedelta(days=15), coverage_status="complete", evidence_references=[], policy_revision=1))
            session.flush()
            session.add(Finding(id=fndid, institution_id=inst_id, program_id=prog_id, created_at=now - timedelta(days=15)))
            session.flush()
            session.add(FindingRevision(institution_id=inst_id, program_id=prog_id, finding_id=fndid, revision=1, scope_type="cohort", cohort_id=cohort_id, triggering_signal_id=sigid, snapshot_at=now - timedelta(days=15), evidence_links=[], created_at=now - timedelta(days=15)))
            session.flush()
            session.add(Proposal(id=pid, institution_id=inst_id, program_id=prog_id, kind="intervention_plan", revision=1, status="approved", content={}, content_hash="c" * 64, finding_id=fndid, finding_revision=1, configuration_revision=1, created_by=access_admin_id))
            session.flush()
            session.add(ProposalApproval(id=aid, institution_id=inst_id, program_id=prog_id, proposal_id=pid, proposal_revision=1, proposal_content={}, content_hash="c" * 64, finding_id=fndid, finding_revision=1, configuration_revision=1, approver_id=access_admin_id, correlation_id=uuid4()))
            session.flush()
            session.add(FindingMembership(institution_id=inst_id, program_id=prog_id, finding_id=fndid, finding_revision=1, enrollment_id=eid))
            session.flush()
            session.add(ProposalApprovalTarget(institution_id=inst_id, program_id=prog_id, approval_id=aid, enrollment_id=eid, finding_id=fndid, finding_revision=1))
            session.flush()
            session.add(Intervention(id=ivid, institution_id=inst_id, program_id=prog_id, approval_id=aid, enrollment_id=eid, intervention_type="academic_follow_up", consent_status="granted", delivery_status="delivered"))
            session.flush()
            session.add(OutcomeObservation(institution_id=inst_id, program_id=prog_id, intervention_id=ivid, observation_type="re_engagement", window_start=now - timedelta(days=10), window_end=now, coverage_status="complete", eligible_event_count=1, qualifying_event_count=1, measured_value={"reengaged": True}))

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    try:
        admin_hdr = make_jwt(admin_sub, ["/access-admins"])

        # Non-escalation checks (A02): cannot map academic_operations_manager or self-escalate own group
        esc_role = client.post(
            "/api/v1/access/group-mappings",
            headers=admin_hdr,
            json={
                "institution_id": str(inst_id),
                "issuer": issuer,
                "group_name": "/auditors",
                "role": "academic_operations_manager",
            },
        )
        assert esc_role.status_code == 403

        esc_self = client.post(
            "/api/v1/access/group-mappings",
            headers=admin_hdr,
            json={
                "institution_id": str(inst_id),
                "issuer": issuer,
                "group_name": "/access-admins",
                "role": "auditor",
            },
        )
        assert esc_self.status_code == 403

        # Preview & publish mapping 1: /da-auditors -> Data Analytics only
        m1 = client.post(
            "/api/v1/access/group-mappings",
            headers=admin_hdr,
            json={
                "institution_id": str(inst_id),
                "issuer": issuer,
                "group_name": "/da-auditors",
                "role": "auditor",
                "program_id": str(prog_da_id),
                "reason": "Grant Data Analytics auditor via SSO group",
            },
        ).json()
        # Cannot publish unpreviewed draft
        unprev = client.post(
            f"/api/v1/access/group-mappings/{m1['id']}/publish",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 1},
        )
        assert unprev.status_code == 409
        assert client.post(
            f"/api/v1/access/group-mappings/{m1['id']}/preview",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 1},
        ).status_code == 200
        assert client.post(
            f"/api/v1/access/group-mappings/{m1['id']}/publish",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 2},
        ).status_code == 200

        # Preview & publish mapping 2: /ce-auditors -> Cloud Engineering
        m2 = client.post(
            "/api/v1/access/group-mappings",
            headers=admin_hdr,
            json={
                "institution_id": str(inst_id),
                "issuer": issuer,
                "group_name": "/ce-auditors",
                "role": "auditor",
                "program_id": str(prog_ce_id),
                "reason": "Grant Cloud Engineering auditor via SSO group",
            },
        ).json()
        client.post(
            f"/api/v1/access/group-mappings/{m2['id']}/preview",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 1},
        )
        client.post(
            f"/api/v1/access/group-mappings/{m2['id']}/publish",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 2},
        )

        # AuthenticatedPrincipal shape remains unchanged
        principal_only = oidc.verify_oidc_token(
            make_jwt(sso_sub, ["/da-auditors"])["Authorization"].split()[1]
        )
        assert principal_only["groups"] == ["/da-auditors"]

        # SSO user with both groups exports BOTH programs with CSV formula neutralization
        sso_hdr_both = make_jwt(sso_sub, ["/da-auditors", "/ce-auditors", "/unmapped-group"])
        ctx_resp = client.get("/api/v1/context", headers=sso_hdr_both)
        assert ctx_resp.status_code == 200, ctx_resp.text
        assert len(ctx_resp.json()["institutions"][0]["programs"]) == 2

        csv_both = client.get(
            "/api/v1/outcomes/export",
            headers=sso_hdr_both,
            params={"institution_id": str(inst_id), "format": "csv"},
        )
        assert csv_both.status_code == 200, csv_both.text
        assert csv_both.headers["X-Export-Count"] == "2"
        assert "'=DataAnalytics" in csv_both.text  # CSV injection formula neutralized

        # Revoke Cloud Engineering group mapping -> immediate revocation even with cached JWT
        rev_m2 = client.post(
            f"/api/v1/access/group-mappings/{m2['id']}/revoke",
            headers=admin_hdr,
            json={
                "institution_id": str(inst_id),
                "expected_revision": 3,
                "reason": "Revoke Cloud Engineering access",
            },
        )
        assert rev_m2.status_code == 200

        csv_after_revoke = client.get(
            "/api/v1/outcomes/export",
            headers=sso_hdr_both,
            params={"institution_id": str(inst_id), "format": "csv"},
        )
        assert csv_after_revoke.status_code == 200
        assert csv_after_revoke.headers["X-Export-Count"] == "1"
        assert "Cloud Engineering" not in csv_after_revoke.text

        ce_forbidden = client.get(
            "/api/v1/outcomes/export",
            headers=sso_hdr_both,
            params={"institution_id": str(inst_id), "program_id": str(prog_ce_id)},
        )
        assert ce_forbidden.status_code == 403
        assert client.get(
            "/api/v1/outcomes",
            headers=sso_hdr_both,
            params={"institution_id": str(inst_id), "program_id": str(prog_ce_id)},
        ).status_code == 403

        # Team-scoped IdP group mapping works across legacy P1 routes (/cases, /operations/summary)
        m_team = client.post(
            "/api/v1/access/group-mappings",
            headers=admin_hdr,
            json={
                "institution_id": str(inst_id),
                "issuer": issuer,
                "group_name": "/da-alpha-counselors",
                "role": "counselor",
                "program_id": str(prog_da_id),
                "team_id": "ops-alpha",
                "reason": "Grant team-scoped counselor access via IdP group",
            },
        ).json()
        client.post(
            f"/api/v1/access/group-mappings/{m_team['id']}/preview",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 1},
        )
        assert client.post(
            f"/api/v1/access/group-mappings/{m_team['id']}/publish",
            headers=admin_hdr,
            json={"institution_id": str(inst_id), "expected_revision": 2},
        ).status_code == 200

        sso_hdr_alpha = make_jwt(sso_sub, ["/da-alpha-counselors"])
        alpha_cases = client.get(
            "/api/v1/cases",
            headers=sso_hdr_alpha,
            params={"institution_id": str(inst_id), "program_id": str(prog_da_id)},
        )
        assert alpha_cases.status_code == 200, alpha_cases.text
        case_ids_returned = [item["id"] for item in alpha_cases.json()["items"]]
        assert case_ids_returned == [str(alpha_case_id)]
        assert client.get(
            f"/api/v1/cases/{beta_case_id}",
            headers=sso_hdr_alpha,
            params={"institution_id": str(inst_id)},
        ).status_code == 404
        ops_sum = client.get(
            "/api/v1/operations/summary",
            headers=sso_hdr_alpha,
            params={"institution_id": str(inst_id), "program_id": str(prog_da_id)},
        )
        assert ops_sum.status_code == 200
        assert ops_sum.json()["open_cases"] == 1
        assert client.get(
            "/api/v1/access/group-mappings",
            headers=sso_hdr_alpha,
            params={"institution_id": str(inst_id)},
        ).status_code == 403

        # Deactivating Team revokes IdP group access immediately on legacy & P5 routes
        with factory.begin() as session:
            t_alpha = session.execute(
                select(Team).where(
                    Team.institution_id == inst_id,
                    Team.program_id == prog_da_id,
                    Team.id == "ops-alpha",
                )
            ).scalar_one()
            t_alpha.status = "inactive"
        assert client.get(
            "/api/v1/cases",
            headers=sso_hdr_alpha,
            params={"institution_id": str(inst_id), "program_id": str(prog_da_id)},
        ).status_code == 404

        # Re-issued JWT without any mapped group -> zero access immediately
        sso_hdr_none = make_jwt(sso_sub, ["/unmapped-only"])
        assert client.get("/api/v1/outcomes", headers=sso_hdr_none, params={"institution_id": str(inst_id)}).status_code == 404
        assert client.get("/api/v1/context", headers=sso_hdr_none).json()["institutions"] == []

    finally:
        app.dependency_overrides.clear()


def test_v05_3_retention_policy_immutability_and_rollout_readiness_gating(monkeypatch):
    """V-05.3: Retention preserves statutory ledgers; rollout disposition blocks approval without customer targets."""
    factory = get_session_factory()
    inst_id = uuid4()
    prog_id = uuid4()
    cohort_id = uuid4()
    actor_id = uuid4()
    issuer = f"https://v053-{uuid4().hex[:6]}.example"
    now = datetime.now(timezone.utc)

    with factory.begin() as session:
        session.add(Institution(id=inst_id, name="Northbridge V053", code=f"NB53-{uuid4().hex[:8]}"))
        session.flush()
        session.add(Program(id=prog_id, institution_id=inst_id, name="Data Analytics", code=f"DA-{uuid4().hex[:6]}"))
        session.flush()
        session.add(Cohort(id=cohort_id, institution_id=inst_id, program_id=prog_id, name="Cohort 12", academic_year="2026-2027", code=f"C12-{uuid4().hex[:6]}"))
        session.flush()
        session.add(UserIdentity(id=actor_id, issuer=issuer, subject=f"ops-{actor_id}", status="active"))
        session.flush()
        session.add(
            AccessGrant(
                institution_id=inst_id,
                user_id=actor_id,
                role="technical_operator",
                granted_by=actor_id,
                status="active",
                revision=1,
            )
        )
        session.flush()
        # Expired 45-day idempotency cache + fresh 2-day idempotency cache
        session.add_all([
            IdempotencyRecord(
                institution_id=inst_id,
                actor_id=str(actor_id),
                operation="op-old",
                idempotency_key="k-old",
                request_hash="d" * 64,
                response_status=200,
                response_body={"ok": True},
                created_at=now - timedelta(days=45),
            ),
            IdempotencyRecord(
                institution_id=inst_id,
                actor_id=str(actor_id),
                operation="op-fresh",
                idempotency_key="k-fresh",
                request_hash="e" * 64,
                response_status=200,
                response_body={"ok": True},
                created_at=now - timedelta(days=2),
            ),
        ])

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        return AuthenticatedPrincipal(user_id=actor_id, issuer=issuer, subject=f"ops-{actor_id}")

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)

    try:
        # 1. Configure retention policy (targets_customer_approved=False)
        pol = client.put(
            "/api/v1/readiness/retention-policy",
            json={
                "institution_id": str(inst_id),
                "ephemeral_idempotency_days": 30,
                "audit_ledger_retention_days": 2555,
                "targets_customer_approved": False,
            },
        )
        assert pol.status_code == 200, pol.text

        # 2. Dry-run finds 1 expired cache row without deleting it
        dry = client.post(
            "/api/v1/readiness/retention-runs",
            json={"institution_id": str(inst_id), "dry_run": True},
        )
        assert dry.status_code == 201
        assert dry.json()["measured_metrics"]["eligible_ephemeral_idempotency_records"] == 1
        assert dry.json()["measured_metrics"]["purged_ephemeral_idempotency_records"] == 0

        # 3. Execute retention run -> purges ONLY expired cache row, preserves fresh cache
        real_run = client.post(
            "/api/v1/readiness/retention-runs",
            json={"institution_id": str(inst_id), "dry_run": False},
        )
        assert real_run.status_code == 201
        assert real_run.json()["measured_metrics"]["purged_ephemeral_idempotency_records"] == 1
        assert real_run.json()["measured_metrics"]["immutable_ledgers_untouched"] is True

        with factory() as session:
            rem = session.scalars(
                select(IdempotencyRecord).where(IdempotencyRecord.institution_id == inst_id)
            ).all()
            assert [r.idempotency_key for r in rem] == ["k-fresh"]

        # 4. Cannot approve rollout while targets_customer_approved is False
        blocked_approve = client.post(
            "/api/v1/readiness/rollout-disposition",
            json={
                "institution_id": str(inst_id),
                "disposition": "approved",
                "targets_customer_approved": False,
                "notes": "Should be blocked without customer target sign-off",
            },
        )
        assert blocked_approve.status_code == 409

        # 5. Record load benchmark & restore drill measurements, keep rollout open cleanly
        assert client.post(
            "/api/v1/readiness/measurements",
            json={
                "institution_id": str(inst_id),
                "record_type": "load_benchmark",
                "status": "passed",
                "measured_metrics": {"p95_ms": 42.1, "error_rate": 0.0},
                "targets_customer_approved": False,
                "evidence_reference": "docs/phase-evidence/P5/load_benchmark_results.json",
            },
        ).status_code == 201
        assert client.post(
            "/api/v1/readiness/measurements",
            json={
                "institution_id": str(inst_id),
                "record_type": "restore_drill",
                "status": "passed",
                "measured_metrics": {"restore_seconds": 3.4},
                "targets_customer_approved": False,
                "evidence_reference": "docs/phase-evidence/P5/backup_restore_drill_log.md",
            },
        ).status_code == 201

        open_disp = client.post(
            "/api/v1/readiness/rollout-disposition",
            json={
                "institution_id": str(inst_id),
                "disposition": "open",
                "targets_customer_approved": False,
                "notes": "Provisional targets passed; customer target sign-off still pending.",
            },
        )
        assert open_disp.status_code == 201
        assert open_disp.json()["status"] == "open"
        assert open_disp.json()["measured_metrics"]["has_passing_load_benchmark"] is True
        assert open_disp.json()["measured_metrics"]["has_passing_restore_drill"] is True

        # Immutability trigger check on operational_readiness_records
        with factory() as session:
            rec_id = session.scalar(
                select(OperationalReadinessRecord.id)
                .where(OperationalReadinessRecord.institution_id == inst_id)
                .limit(1)
            )
            with pytest.raises(DBAPIError):
                session.execute(
                    text("DELETE FROM operational_readiness_records WHERE id = :id"),
                    {"id": str(rec_id)},
                )
                session.commit()

        # Verify P5 Alembic downgrade refuses silently dropping historical outcome_review rows
        import importlib
        mig = importlib.import_module(
            "backend.alembic.versions.f1b8c3d7e200_add_p5_outcomes_idp_mapping_readiness"
        )
        monkeypatch.setattr(
            mig.op,
            "get_bind",
            lambda: SimpleNamespace(
                execute=lambda stmt: SimpleNamespace(scalar_one=lambda: 1)
            ),
        )
        with pytest.raises(RuntimeError, match="Cannot safely downgrade P5 migration"):
            mig.downgrade()

    finally:
        app.dependency_overrides.clear()

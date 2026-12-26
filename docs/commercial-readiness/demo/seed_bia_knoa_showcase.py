"""Idempotent, isolated synthetic showcase seeder for Stage B Step 5 (BIA & Knoa Labs).

Creates a single dedicated, clearly-labeled institution:
  ``BIA & Knoa Labs Showcase [SYNTHETIC DEMO]``

Safety boundaries:
- Never modifies or deletes ``CohortOps Demonstration Institution`` or any other tenant.
- Never modifies Keycloak realm users or creates privileged ``access_administrator`` grants.
- Assigns only existing non-escalated demo roles (``program_owner``, ``technical_operator``,
  ``configuration_administrator``) to the existing verified demonstration identity
  ``dedecf6e-af29-4b1f-8c81-c8347f60fc9a`` inside the isolated showcase institution, plus two
  synthetic non-login counselor profiles inside ``eligible_owners``.
- Uses ``verification-mock`` and ``synthetic_outreach`` (``*@cohortops.example``) only; makes
  zero external Gemini or live messaging calls.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from backend.app.services.configuration_service import (
    _content_hash,
    resolve_active_outreach_configuration,
)

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.c02_controls import ConnectorRefreshRun, WorkloadQuotaPolicy
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.cases import CaseEvent, FollowUp, SupportCase
from backend.app.models.configuration import (
    Configuration,
    ConfigurationEvent,
    ConfigurationRevision,
)
from backend.app.models.findings import Finding, FindingMembership, FindingRevision
from backend.app.models.interventions import Intervention, OutcomeObservation
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorFeedHealth,
    SupportPolicyRun,
)
from backend.app.models.p4_coordination import (
    ActionCommand,
    ActionCommandTarget,
    InterventionDeliveryAttempt,
    LearnerConsent,
)
from backend.app.models.p5_outcomes import OutcomeWindow
from backend.app.models.proposals import (
    Proposal,
    ProposalApproval,
    ProposalApprovalTarget,
)
from backend.app.models.signals import Signal
from backend.app.models.teams import Team


SHOWCASE_NS = uuid.UUID("6d6c3a10-2e5b-4a34-9d25-5e6c8a001001")
INST_ID = uuid.uuid5(SHOWCASE_NS, "bia-knoa-synthetic-showcase.cohortops.example")

DEMO_OPERATOR_ID = uuid.UUID("dedecf6e-af29-4b1f-8c81-c8347f60fc9a")
COUNSELOR_AARAV_ID = uuid.uuid5(SHOWCASE_NS, "counselor:aarav-mehta")
COUNSELOR_PRIYA_ID = uuid.uuid5(SHOWCASE_NS, "counselor:priya-nair")
SYNTH_ISSUER = "http://localhost:8180/realms/cohortops"


def uid(key: str) -> uuid.UUID:
    return uuid.uuid5(SHOWCASE_NS, key)


def stable_hash(payload: object) -> str:
    return _content_hash(payload)


def reconcile_existing_showcase(session, now: datetime) -> dict:
    """Idempotently align mutable showcase state without modifying immutable audit ledgers."""
    prog_bia_id = uid("prog:bia-ds-genai")
    prog_knoa_id = uid("prog:knoa-agentic-qa")

    # Replace any institution-wide program_owner grant with explicit per-program grants
    legacy_grant = session.get(AccessGrant, uid("grant:op-owner"))
    if legacy_grant is not None:
        session.delete(legacy_grant)
        session.flush()

    for gid, pid in [
        (uid("grant:op-owner-bia"), prog_bia_id),
        (uid("grant:op-owner-knoa"), prog_knoa_id),
    ]:
        if session.get(AccessGrant, gid) is None:
            session.add(
                AccessGrant(
                    id=gid,
                    institution_id=INST_ID,
                    user_id=DEMO_OPERATOR_ID,
                    program_id=pid,
                    cohort_id=None,
                    role="program_owner",
                    granted_by=DEMO_OPERATOR_ID,
                    status="active",
                    revision=1,
                )
            )
    session.flush()

    # Align content hashes with exact configuration_service._content_hash serialization
    revs = session.scalars(
        select(ConfigurationRevision).where(ConfigurationRevision.institution_id == INST_ID)
    ).all()
    model_hash = None
    for rev in revs:
        computed = _content_hash(rev.content)
        if rev.content_hash != computed:
            rev.content_hash = computed
        if rev.configuration_id == uid("cfg:bia-model"):
            model_hash = computed
    session.flush()

    if model_hash:
        runs = session.scalars(
            select(AgentRun).where(
                AgentRun.institution_id == INST_ID,
                AgentRun.configuration_id == uid("cfg:bia-model"),
            )
        ).all()
        for run in runs:
            if run.configuration_hash != model_hash:
                run.configuration_hash = model_hash
        session.flush()

    # Ensure Knoa unknown_delivery target links to existing case:knoa-1 for drill-down parity
    old_tgt = session.get(ActionCommandTarget, uid("cmdtgt:knoa:unknown5"))
    if old_tgt is not None:
        session.delete(old_tgt)
        session.flush()

    iv1 = session.get(Intervention, uid("iv:knoa:1"))
    iv5 = session.get(Intervention, uid("iv:knoa:5"))
    if iv1 is not None:
        iv1.delivery_status = "unknown"
        iv1.provider_correlation_id = "synth-knoa-corr-02"
        iv1.delivered_at = None
    if iv5 is not None:
        iv5.delivery_status = "delivered"
        iv5.provider_correlation_id = "synth-knoa-corr-06"
        iv5.delivered_at = iv5.delivered_at or (now - timedelta(days=3))
    session.flush()

    if iv1 is not None and session.get(ActionCommandTarget, uid("cmdtgt:knoa:unknown1")) is None:
        session.add(
            ActionCommandTarget(
                id=uid("cmdtgt:knoa:unknown1"),
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                command_id=uid("cmd:knoa-campaign"),
                approval_id=uid("app:knoa-campaign"),
                enrollment_id=iv1.enrollment_id,
                case_id=uid("case:knoa-1"),
                target_team_id="knoa-tech-mentors",
                target_assignee_id=str(COUNSELOR_PRIYA_ID),
                playbook_key="missed_milestone_check_in",
                channel="synthetic_outreach",
                execution_status="unknown_delivery",
                attempt_count=1,
                provider_idempotency_key="pid-knoa-1",
                provider_correlation_id="synth-knoa-corr-02",
                intervention_id=iv1.id,
                failure_code="webhook_delivery_ack_timeout",
                executed_at=now - timedelta(days=3),
            )
        )
    session.flush()

    bia_out = resolve_active_outreach_configuration(session, institution_id=INST_ID, program_id=prog_bia_id)
    knoa_out = resolve_active_outreach_configuration(session, institution_id=INST_ID, program_id=prog_knoa_id)
    return {
        "institution_id": str(INST_ID),
        "institution_name": "BIA & Knoa Labs Showcase [SYNTHETIC DEMO]",
        "mode": "reconciled_idempotently",
        "outreach_active": {"bia": bia_out is not None, "knoa": knoa_out is not None},
        "learners": 22,
        "complete_coverage_learners": 20,
        "confirmed_contacts": 14,
        "responses_recorded": 11,
        "observed_reengagements": 9,
        "inadequate_coverage_excluded": 2,
        "unknown_deliveries_held": 1,
    }


def seed_showcase() -> dict:
    factory = get_session_factory()
    now = datetime.now(timezone.utc)

    with factory.begin() as session:
        operator = session.get(UserIdentity, DEMO_OPERATOR_ID)
        if operator is None:
            raise RuntimeError(
                f"Verified operator identity {DEMO_OPERATOR_ID} not found; start Keycloak/seed demo DB first."
            )

        if session.get(Institution, INST_ID) is not None:
            return reconcile_existing_showcase(session, now)

        # Synthetic non-login counselor staff identities (in eligible_owners only)
        for cid, subj in [
            (COUNSELOR_AARAV_ID, "Aarav Mehta · Senior Advisor [SYNTHETIC]"),
            (COUNSELOR_PRIYA_ID, "Priya Nair · Technical Mentor [SYNTHETIC]"),
        ]:
            if session.get(UserIdentity, cid) is None:
                session.add(
                    UserIdentity(
                        id=cid,
                        issuer=SYNTH_ISSUER,
                        subject=subj,
                        status="active",
                    )
                )
        session.flush()

        # 1. Institution, Programs & Cohorts
        session.add(
            Institution(
                id=INST_ID,
                name="BIA & Knoa Labs Showcase [SYNTHETIC DEMO]",
                code="SYNTH-BIA-KNOA",
            )
        )
        session.flush()

        prog_bia_id = uid("prog:bia-ds-genai")
        prog_knoa_id = uid("prog:knoa-agentic-qa")
        session.add_all([
            Program(
                id=prog_bia_id,
                institution_id=INST_ID,
                name="BIA Data Science & GenAI Diploma",
                code="BIA-DS-GENAI",
            ),
            Program(
                id=prog_knoa_id,
                institution_id=INST_ID,
                name="Knoa Agentic AI & QA Track",
                code="KNOA-AA-QA",
            ),
        ])
        session.flush()

        cohort_bia_id = uid("cohort:bia-batch-14")
        cohort_knoa_id = uid("cohort:knoa-cohort-04")
        session.add_all([
            Cohort(
                id=cohort_bia_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                name="BIA Mumbai & Live-Online · Batch 14",
                academic_year="2026-27",
                code="BIA-B14",
                revision=1,
            ),
            Cohort(
                id=cohort_knoa_id,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                name="Knoa Calicut Tech Cohort 04",
                academic_year="2026-27",
                code="KNOA-C04",
                revision=1,
            ),
        ])
        session.flush()

        # 2. Support Teams & Scoped Access Grants
        session.add_all([
            Team(
                institution_id=INST_ID,
                program_id=prog_bia_id,
                id="bia-campus-success",
                name="BIA Campus & Online Success Team",
            ),
            Team(
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                id="knoa-tech-mentors",
                name="Knoa Technical Mentor Team",
            ),
        ])
        session.flush()

        session.add_all([
            AccessGrant(
                id=uid("grant:op-owner-bia"),
                institution_id=INST_ID,
                user_id=DEMO_OPERATOR_ID,
                program_id=prog_bia_id,
                cohort_id=None,
                role="program_owner",
                granted_by=DEMO_OPERATOR_ID,
                status="active",
                revision=1,
            ),
            AccessGrant(
                id=uid("grant:op-owner-knoa"),
                institution_id=INST_ID,
                user_id=DEMO_OPERATOR_ID,
                program_id=prog_knoa_id,
                cohort_id=None,
                role="program_owner",
                granted_by=DEMO_OPERATOR_ID,
                status="active",
                revision=1,
            ),
            AccessGrant(
                id=uid("grant:op-tech"),
                institution_id=INST_ID,
                user_id=DEMO_OPERATOR_ID,
                program_id=None,
                cohort_id=None,
                role="technical_operator",
                granted_by=DEMO_OPERATOR_ID,
                status="active",
                revision=1,
            ),
            AccessGrant(
                id=uid("grant:op-cfg"),
                institution_id=INST_ID,
                user_id=DEMO_OPERATOR_ID,
                program_id=None,
                cohort_id=None,
                role="configuration_administrator",
                granted_by=DEMO_OPERATOR_ID,
                status="active",
                revision=1,
            ),
            AccessGrant(
                id=uid("grant:aarav-bia"),
                institution_id=INST_ID,
                user_id=COUNSELOR_AARAV_ID,
                program_id=prog_bia_id,
                cohort_id=cohort_bia_id,
                team_id="bia-campus-success",
                role="counselor",
                granted_by=DEMO_OPERATOR_ID,
                status="active",
                revision=1,
            ),
            AccessGrant(
                id=uid("grant:priya-knoa"),
                institution_id=INST_ID,
                user_id=COUNSELOR_PRIYA_ID,
                program_id=prog_knoa_id,
                cohort_id=cohort_knoa_id,
                team_id="knoa-tech-mentors",
                role="counselor",
                granted_by=DEMO_OPERATOR_ID,
                status="active",
                revision=1,
            ),
        ])
        session.flush()

        # Quota policies enabled cleanly for showcase runs (mocked, no live Gemini)
        for qk in ["p3_cohort_investigation", "p3_learner_case_preparation", "p5_outcome_review"]:
            session.add(
                WorkloadQuotaPolicy(
                    id=uid(f"quota:{qk}"),
                    institution_id=INST_ID,
                    workload_key=qk,
                    enabled=True,
                    window_seconds=3600,
                    max_units=50,
                )
            )
        session.flush()

        # 3. Versioned Model, Outreach & Policy Configurations (Published)
        cfg_bia_model_id = uid("cfg:bia-model")
        bia_model_content = {
            "provider": "verification-mock",
            "deployment": "verification-mock-v1",
            "enabled": True,
            "allowed_capabilities": [
                "cohort_investigation",
                "learner_case_preparation",
                "outcome_review",
            ],
            "program_scope": str(prog_bia_id),
            "data_categories": [
                "cohort_metrics",
                "cohort_membership",
                "activity_timeline",
                "redacted_notes",
                "case_history",
                "intervention_outcomes",
            ],
            "timeout_seconds": 10,
            "max_tool_calls": 3,
            "max_context_items": 25,
        }
        bia_model_hash = stable_hash(bia_model_content)
        session.add(
            Configuration(
                id=cfg_bia_model_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                kind="model",
                current_revision=1,
                published_revision=1,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ConfigurationRevision(
                id=uid("cfgrev:bia-model:1"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                configuration_id=cfg_bia_model_id,
                revision=1,
                status="published",
                content=bia_model_content,
                content_hash=bia_model_hash,
                credential_binding=None,
                tested_at=now - timedelta(days=5),
                tested_by=DEMO_OPERATOR_ID,
                test_result={"passed": True, "provider": "verification-mock"},
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ConfigurationEvent(
                id=uid("cfgev:bia-model:published"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                configuration_id=cfg_bia_model_id,
                revision=1,
                actor_id=DEMO_OPERATOR_ID,
                action="published",
                correlation_id=uid("corr:cfg:bia-model"),
                decision_at=now - timedelta(days=5),
            )
        )

        cfg_outreach_id = uid("cfg:bia-outreach")
        outreach_content = {
            "channel": "synthetic_outreach",
            "adapter": "synthetic_controlled",
            "approved_sender": "student-success@cohortops.example",
            "program_scope": str(prog_bia_id),
            "consent_policy": "required",
            "template_version": "p4-v1",
            "allowed_test_destinations": ["*@cohortops.example", "synthetic:*"],
            "playbooks": {
                "missed_milestone_check_in": {
                    "title": "Missed Milestone Check-In",
                    "intervention_type": "academic_follow_up",
                    "requires_consent": True,
                    "follow_up_days": 3,
                    "message_template": "Checking in on your Week 4 milestone lab support options.",
                },
                "counselor_assignment_check_in": {
                    "title": "Counselor Assignment Check-In",
                    "intervention_type": "counselor_review",
                    "requires_consent": False,
                    "follow_up_days": 2,
                    "message_template": "An academic advisor has been assigned to support your upcoming session.",
                },
            },
            "escalation_policy": {
                "overdue_threshold_hours": 24,
                "max_active_cases_per_counselor": 10,
                "eligible_teams": ["bia-campus-success"],
                "auto_escalation_enabled": False,
            },
            "enabled": True,
        }
        session.add(
            Configuration(
                id=cfg_outreach_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                kind="outreach",
                current_revision=1,
                published_revision=1,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ConfigurationRevision(
                id=uid("cfgrev:bia-outreach:1"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                configuration_id=cfg_outreach_id,
                revision=1,
                status="published",
                content=outreach_content,
                content_hash=stable_hash(outreach_content),
                tested_at=now - timedelta(days=5),
                tested_by=DEMO_OPERATOR_ID,
                test_result={"passed": True, "adapter": "synthetic_controlled"},
                created_by=DEMO_OPERATOR_ID,
            )
        )

        # Knoa outreach configuration so Team Workload shows Published & Active on Knoa too
        cfg_knoa_out_id = uid("cfg:knoa-outreach")
        knoa_out_content = {
            **outreach_content,
            "program_scope": str(prog_knoa_id),
            "escalation_policy": {
                **outreach_content["escalation_policy"],
                "eligible_teams": ["knoa-tech-mentors"],
            },
        }
        session.add(
            Configuration(
                id=cfg_knoa_out_id,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                kind="outreach",
                current_revision=1,
                published_revision=1,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ConfigurationRevision(
                id=uid("cfgrev:knoa-outreach:1"),
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                configuration_id=cfg_knoa_out_id,
                revision=1,
                status="published",
                content=knoa_out_content,
                content_hash=stable_hash(knoa_out_content),
                tested_at=now - timedelta(days=4),
                tested_by=DEMO_OPERATOR_ID,
                test_result={"passed": True, "adapter": "synthetic_controlled"},
                created_by=DEMO_OPERATOR_ID,
            )
        )

        cfg_policy_id = uid("cfg:bia-policy")
        policy_content = {
            "rule": "attendance_and_capstone_velocity",
            "attendance_threshold": 75,
            "missed_submissions_threshold": 2,
        }
        session.add(
            Configuration(
                id=cfg_policy_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                kind="policy",
                current_revision=1,
                published_revision=1,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ConfigurationRevision(
                id=uid("cfgrev:bia-policy:1"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                configuration_id=cfg_policy_id,
                revision=1,
                status="published",
                content=policy_content,
                content_hash=stable_hash(policy_content),
                tested_at=now - timedelta(days=5),
                tested_by=DEMO_OPERATOR_ID,
                test_result={"passed": True},
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()

        # 4. Read-Only Connectors, Feed Health, Checkpoints & Policy Evaluations
        conn_bia_id = uid("conn:bia-crm-attendance")
        conn_knoa_id = uid("conn:knoa-lms-lab")
        session.add_all([
            Connector(
                id=conn_bia_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                connector_key="bia-crm-attendance-synth",
                name="BIA Academic CRM & Attendance Feed (Read-Only Synthetic)",
                status="active",
                revision=1,
            ),
            Connector(
                id=conn_knoa_id,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                connector_key="knoa-lms-lab-synth",
                name="Knoa LMS Lab & Assessment Sync (Read-Only Synthetic)",
                status="active",
                revision=1,
            ),
        ])
        session.flush()

        rr_bia_id = uid("refresh:bia-01")
        rr_knoa_ok_id = uid("refresh:knoa-01")
        rr_knoa_fail_id = uid("refresh:knoa-02")
        session.add_all([
            ConnectorRefreshRun(
                id=rr_bia_id,
                institution_id=INST_ID,
                connector_id=conn_bia_id,
                requested_by=DEMO_OPERATOR_ID,
                status="succeeded",
                source_watermark="bia-crm-b14-20261224",
                records_seen=14,
                records_created=14,
                records_updated=2,
                started_at=now - timedelta(hours=3),
                completed_at=now - timedelta(hours=3) + timedelta(seconds=8),
            ),
            ConnectorRefreshRun(
                id=rr_knoa_ok_id,
                institution_id=INST_ID,
                connector_id=conn_knoa_id,
                requested_by=DEMO_OPERATOR_ID,
                status="succeeded",
                source_watermark="knoa-lms-c04-20261220",
                records_seen=8,
                records_created=8,
                records_updated=0,
                started_at=now - timedelta(days=2),
                completed_at=now - timedelta(days=2) + timedelta(seconds=6),
            ),
            ConnectorRefreshRun(
                id=rr_knoa_fail_id,
                institution_id=INST_ID,
                connector_id=conn_knoa_id,
                requested_by=DEMO_OPERATOR_ID,
                status="failed",
                failure_code="upstream_partial_window_timeout",
                records_seen=5,
                records_created=0,
                records_updated=0,
                started_at=now - timedelta(hours=18),
                completed_at=now - timedelta(hours=18) + timedelta(seconds=12),
            ),
        ])
        session.flush()

        session.add_all([
            ConnectorFeedHealth(
                id=uid("health:bia"),
                institution_id=INST_ID,
                connector_id=conn_bia_id,
                status="fresh",
                freshness_limit_seconds=86400,
                last_attempt_at=now - timedelta(hours=3),
                last_success_at=now - timedelta(hours=3),
                last_failure_code=None,
            ),
            ConnectorFeedHealth(
                id=uid("health:knoa"),
                institution_id=INST_ID,
                connector_id=conn_knoa_id,
                status="stale",
                freshness_limit_seconds=86400,
                last_attempt_at=now - timedelta(hours=18),
                last_success_at=now - timedelta(days=2),
                last_failure_code="upstream_partial_window_timeout",
            ),
            ConnectorCheckpoint(
                id=uid("ckpt:bia"),
                institution_id=INST_ID,
                connector_id=conn_bia_id,
                source_watermark="bia-crm-b14-20261224",
                last_successful_run_id=rr_bia_id,
            ),
            ConnectorCheckpoint(
                id=uid("ckpt:knoa"),
                institution_id=INST_ID,
                connector_id=conn_knoa_id,
                source_watermark="knoa-lms-c04-20261220",
                last_successful_run_id=rr_knoa_ok_id,
            ),
            SupportPolicyRun(
                id=uid("polrun:bia"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                configuration_id=cfg_policy_id,
                configuration_revision=1,
                refresh_run_id=rr_bia_id,
                status="completed",
                findings_generation_status="completed",
                evaluated_count=14,
                affected_count=8,
                result_summary={
                    "metric": "attendance_and_capstone_velocity",
                    "threshold": {"operator": "below", "value": 75},
                    "cohorts": {
                        str(cohort_bia_id): {
                            "evaluated_count": 14,
                            "affected_count": 8,
                            "mean_attendance_rate": 72.4,
                            "records_with_missed_submissions": 6,
                        }
                    },
                },
                started_at=now - timedelta(hours=3),
                completed_at=now - timedelta(hours=3) + timedelta(seconds=2),
            ),
        ])
        session.flush()

        # 5. Synthetic Learners & Enrollments
        # BIA Batch 14: 12 complete-coverage + 2 partial/incomplete excluded = 14 learners
        # Knoa Cohort 04: 8 complete-coverage learners
        bia_enrollments: list[uuid.UUID] = []
        knoa_enrollments: list[uuid.UUID] = []
        bia_learners: list[uuid.UUID] = []
        knoa_learners: list[uuid.UUID] = []

        for idx in range(14):
            lid = uid(f"learner:bia:{idx}")
            eid = uid(f"enr:bia:{idx}")
            bia_learners.append(lid)
            bia_enrollments.append(eid)
            session.add(Learner(id=lid, institution_id=INST_ID, status="active"))
            session.flush()
            session.add(
                Enrollment(
                    id=eid,
                    institution_id=INST_ID,
                    learner_id=lid,
                    program_id=prog_bia_id,
                    cohort_id=cohort_bia_id,
                    status="active",
                    start_at=now - timedelta(days=56),
                )
            )
            session.flush()
            session.add(
                LearnerConsent(
                    id=uid(f"consent:bia:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_bia_id,
                    enrollment_id=eid,
                    channel="synthetic_outreach",
                    consent_status="pending" if idx == 11 else "granted",
                    recipient_destination=f"bia-synth-{idx+1:02d}@cohortops.example",
                    evidence={"source": "synthetic_enrollment_intake"},
                    updated_by=DEMO_OPERATOR_ID,
                )
            )

        for idx in range(8):
            lid = uid(f"learner:knoa:{idx}")
            eid = uid(f"enr:knoa:{idx}")
            knoa_learners.append(lid)
            knoa_enrollments.append(eid)
            session.add(Learner(id=lid, institution_id=INST_ID, status="active"))
            session.flush()
            session.add(
                Enrollment(
                    id=eid,
                    institution_id=INST_ID,
                    learner_id=lid,
                    program_id=prog_knoa_id,
                    cohort_id=cohort_knoa_id,
                    status="active",
                    start_at=now - timedelta(days=42),
                )
            )
            session.flush()
            session.add(
                LearnerConsent(
                    id=uid(f"consent:knoa:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_knoa_id,
                    enrollment_id=eid,
                    channel="synthetic_outreach",
                    consent_status="granted",
                    recipient_destination=f"knoa-synth-{idx+1:02d}@cohortops.example",
                    evidence={"source": "synthetic_enrollment_intake"},
                    updated_by=DEMO_OPERATOR_ID,
                )
            )
        session.flush()

        # 6. Signals, Findings, Revisions & Memberships
        sig_bia_drop = uid("sig:bia-attendance-drop")
        sig_bia_cap = uid("sig:bia-capstone-checkin")
        sig_knoa_lab = uid("sig:knoa-lab-lag")
        sig_learner0_indiv = uid("sig:bia-learner0")

        session.add_all([
            Signal(
                id=sig_bia_drop,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                cohort_id=cohort_bia_id,
                enrollment_id=None,
                concern="Lab attendance & capstone velocity drop",
                measured_at=now - timedelta(days=20),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
                source_watermark="bia-crm-b14-20261224",
            ),
            Signal(
                id=sig_bia_cap,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                cohort_id=cohort_bia_id,
                enrollment_id=None,
                concern="Pre-capstone check-in milestone delay",
                measured_at=now - timedelta(days=6),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
                source_watermark="bia-crm-b14-20261224",
            ),
            Signal(
                id=sig_knoa_lab,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                cohort_id=cohort_knoa_id,
                enrollment_id=None,
                concern="Agentic QA lab submission lag",
                measured_at=now - timedelta(days=5),
                coverage_status="partial",
                evidence_references=[],
                policy_revision=1,
                source_watermark="knoa-lms-c04-20261220",
            ),
            Signal(
                id=sig_learner0_indiv,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                cohort_id=None,
                enrollment_id=bia_enrollments[0],
                concern="Consecutive lab absences before capstone week",
                measured_at=now - timedelta(days=21),
                coverage_status="complete",
                evidence_references=[],
                policy_revision=1,
                source_watermark="bia-crm-b14-20261224",
            ),
        ])
        session.flush()

        fnd_bia_drop = uid("fnd:bia-drop")
        fnd_bia_cap = uid("fnd:bia-cap")
        fnd_knoa_lab = uid("fnd:knoa-lab")
        session.add_all([
            Finding(id=fnd_bia_drop, institution_id=INST_ID, program_id=prog_bia_id, created_at=now - timedelta(days=20)),
            Finding(id=fnd_bia_cap, institution_id=INST_ID, program_id=prog_bia_id, created_at=now - timedelta(days=6)),
            Finding(id=fnd_knoa_lab, institution_id=INST_ID, program_id=prog_knoa_id, created_at=now - timedelta(days=5)),
        ])
        session.flush()

        session.add_all([
            FindingRevision(
                id=uid("frev:bia-drop:1"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                finding_id=fnd_bia_drop,
                revision=1,
                scope_type="cohort",
                cohort_id=cohort_bia_id,
                triggering_signal_id=sig_bia_drop,
                snapshot_at=now - timedelta(days=20),
                evidence_links=[],
            ),
            FindingRevision(
                id=uid("frev:bia-cap:1"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                finding_id=fnd_bia_cap,
                revision=1,
                scope_type="cohort",
                cohort_id=cohort_bia_id,
                triggering_signal_id=sig_bia_cap,
                snapshot_at=now - timedelta(days=6),
                evidence_links=[],
            ),
            FindingRevision(
                id=uid("frev:knoa-lab:1"),
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                finding_id=fnd_knoa_lab,
                revision=1,
                scope_type="cohort",
                cohort_id=cohort_knoa_id,
                triggering_signal_id=sig_knoa_lab,
                snapshot_at=now - timedelta(days=5),
                evidence_links=[],
            ),
        ])
        session.flush()

        # Memberships:
        # Finding 1 (BIA drop): 8 learners (#0..#7 -> #0..#4 open/resolved cases, #5..#7 unassigned review!)
        for idx in range(8):
            session.add(
                FindingMembership(
                    id=uid(f"fmem:bia-drop:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_bia_id,
                    finding_id=fnd_bia_drop,
                    finding_revision=1,
                    enrollment_id=bia_enrollments[idx],
                )
            )
        # Finding 2 (BIA capstone): 4 learners (#6..#9)
        for idx in range(6, 10):
            session.add(
                FindingMembership(
                    id=uid(f"fmem:bia-cap:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_bia_id,
                    finding_id=fnd_bia_cap,
                    finding_revision=1,
                    enrollment_id=bia_enrollments[idx],
                )
            )
        # Finding 3 (Knoa lab lag): 5 learners (#0..#4)
        for idx in range(5):
            session.add(
                FindingMembership(
                    id=uid(f"fmem:knoa-lab:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_knoa_id,
                    finding_id=fnd_knoa_lab,
                    finding_revision=1,
                    enrollment_id=knoa_enrollments[idx],
                )
            )
        session.flush()

        # 7. Learning Activity Timelines (showing progression before -> post outreach recovery)
        le_bia0 = uid("le:bia:0")
        session.add(
            LearningEvent(
                id=le_bia0,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                connector_id=conn_bia_id,
                enrollment_id=bia_enrollments[0],
                external_event_id="bia-crm-b14-lrn00-progress",
                latest_revision=3,
            )
        )
        session.flush()
        le_bia0_rev1_id = uid("lerev:bia:0:1")
        le_bia0_rev2_id = uid("lerev:bia:0:2")
        le_bia0_rev3_id = uid("lerev:bia:0:3")
        session.add_all([
            LearningEventRevision(
                id=le_bia0_rev1_id,
                institution_id=INST_ID,
                learning_event_id=le_bia0,
                revision=1,
                kind="attendance",
                occurred_at=now - timedelta(days=22),
                attendance_rate=42.0,
                missed_submissions=3,
                provenance={"source": "bia_crm_synthetic_demo"},
            ),
            LearningEventRevision(
                id=le_bia0_rev2_id,
                institution_id=INST_ID,
                learning_event_id=le_bia0,
                revision=2,
                kind="attendance",
                occurred_at=now - timedelta(days=11),
                attendance_rate=64.0,
                missed_submissions=1,
                provenance={"source": "bia_crm_synthetic_demo"},
            ),
            LearningEventRevision(
                id=le_bia0_rev3_id,
                institution_id=INST_ID,
                learning_event_id=le_bia0,
                revision=3,
                kind="submission",
                occurred_at=now - timedelta(days=2),
                attendance_rate=94.0,
                missed_submissions=0,
                provenance={"source": "bia_crm_synthetic_demo"},
            ),
        ])
        for b_idx in range(1, 6):
            le_id = uid(f"le:bia:{b_idx}")
            session.add(
                LearningEvent(
                    id=le_id,
                    institution_id=INST_ID,
                    program_id=prog_bia_id,
                    connector_id=conn_bia_id,
                    enrollment_id=bia_enrollments[b_idx],
                    external_event_id=f"bia-crm-b14-lrn{b_idx:02d}-progress",
                    latest_revision=1,
                )
            )
            session.flush()
            session.add(
                LearningEventRevision(
                    id=uid(f"lerev:bia:{b_idx}:1"),
                    institution_id=INST_ID,
                    learning_event_id=le_id,
                    revision=1,
                    kind="attendance",
                    occurred_at=now - timedelta(days=4 + b_idx),
                    attendance_rate=58.0 + b_idx * 5,
                    missed_submissions=2 if b_idx < 3 else 1,
                    provenance={"source": "bia_crm_synthetic_demo"},
                )
            )
        session.flush()

        # 8. Support Cases, Events & Follow-Ups across all lifecycle states
        case_specs = [
            (uid("case:bia-0"), prog_bia_id, bia_enrollments[0], "Attendance drop & Week 4 capstone delay", "in_progress", "bia-campus-success", str(COUNSELOR_AARAV_ID), 2, now + timedelta(days=3)),
            (uid("case:bia-1"), prog_bia_id, bia_enrollments[1], "Missed two supervised Python notebooks", "assigned", "bia-campus-success", str(COUNSELOR_AARAV_ID), 1, now - timedelta(days=1)),
            (uid("case:bia-2"), prog_bia_id, bia_enrollments[2], "Weekend live-online session absences", "awaiting_follow_up", "bia-campus-success", str(COUNSELOR_AARAV_ID), 1, now - timedelta(days=2)),
            (uid("case:bia-3"), prog_bia_id, bia_enrollments[3], "Capstone peer-review participation low", "new", "bia-campus-success", None, 1, now + timedelta(days=2)),
            (uid("case:bia-4"), prog_bia_id, bia_enrollments[4], "Early GenAI lab onboarding gap resolved", "resolved", "bia-campus-success", str(COUNSELOR_AARAV_ID), 2, None),
            (uid("case:knoa-0"), prog_knoa_id, knoa_enrollments[0], "Playwright CI lab PR overdue", "in_progress", "knoa-tech-mentors", str(COUNSELOR_PRIYA_ID), 1, now - timedelta(days=1)),
            (uid("case:knoa-1"), prog_knoa_id, knoa_enrollments[1], "Agentic AI eval fixture unblock", "new", "knoa-tech-mentors", None, 1, now + timedelta(days=1)),
        ]
        for cid, pid, eid, concern, st, tid, aid, rev, due in case_specs:
            session.add(
                SupportCase(
                    id=cid,
                    institution_id=INST_ID,
                    program_id=pid,
                    enrollment_id=eid,
                    concern=concern,
                    status=st,
                    team_id=tid,
                    assignee_id=aid,
                    disposition="Support provided and engagement resumed" if st == "resolved" else None,
                    due_at=due,
                    revision=rev,
                )
            )
            session.flush()
            session.add(
                CaseEvent(
                    id=uid(f"cev:{cid}:1"),
                    institution_id=INST_ID,
                    program_id=pid,
                    case_id=cid,
                    revision=1,
                    event_type="case_created",
                    to_status="new" if rev == 2 else st,
                    actor_id=str(DEMO_OPERATOR_ID),
                    reason="Surfaced from CohortOps synthetic showcase monitoring",
                    occurred_at=now - timedelta(days=19),
                )
            )
            if rev == 2:
                session.add(
                    CaseEvent(
                        id=uid(f"cev:{cid}:2"),
                        institution_id=INST_ID,
                        program_id=pid,
                        case_id=cid,
                        revision=2,
                        event_type="case_resolved" if st == "resolved" else "intervention_dispatched",
                        from_status="new" if st == "resolved" else "assigned",
                        to_status=st,
                        actor_id=str(COUNSELOR_AARAV_ID),
                        reason="Mentor support check-in delivered" if st != "resolved" else "Learner recovered weekly lab cadence",
                        occurred_at=now - timedelta(days=12),
                    )
                )
        session.flush()

        session.add_all([
            FollowUp(
                id=uid("fu:bia0:done"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                case_id=uid("case:bia-0"),
                title="Conduct 1:1 mentor check-in on capstone scope",
                status="completed",
                owner_id=str(COUNSELOR_AARAV_ID),
                due_at=now - timedelta(days=10),
                completed_at=now - timedelta(days=10),
                revision=1,
            ),
            FollowUp(
                id=uid("fu:bia0:open"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                case_id=uid("case:bia-0"),
                title="Verify Week 6 GenAI capstone repository submission",
                status="open",
                owner_id=str(COUNSELOR_AARAV_ID),
                due_at=now + timedelta(days=2),
                revision=1,
            ),
            FollowUp(
                id=uid("fu:bia1:overdue"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                case_id=uid("case:bia-1"),
                title="Review Python lab workbook catch-up",
                status="open",
                owner_id=str(COUNSELOR_AARAV_ID),
                due_at=now - timedelta(days=1),
                revision=1,
            ),
            FollowUp(
                id=uid("fu:bia2:overdue"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                case_id=uid("case:bia-2"),
                title="Confirm DoubtBuster evening refresher attendance",
                status="in_progress",
                owner_id=str(COUNSELOR_AARAV_ID),
                due_at=now - timedelta(days=2),
                revision=1,
            ),
            FollowUp(
                id=uid("fu:knoa0:overdue"),
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                case_id=uid("case:knoa-0"),
                title="Unblock Playwright fixture CI failure with learner",
                status="open",
                owner_id=str(COUNSELOR_PRIYA_ID),
                due_at=now - timedelta(days=1),
                revision=1,
            ),
        ])
        session.flush()

        # 9. Validated AgentRuns (Mocked — zero live Gemini calls!) + Immutable CaseBrief + Closed OutcomeWindow
        win_start = now - timedelta(days=21)
        win_end = now - timedelta(days=1)
        win_bia_id = uid("win:bia-dec-2026")
        session.add(
            OutcomeWindow(
                id=win_bia_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                cohort_id=cohort_bia_id,
                title="BIA Batch 14 Post-Outreach Support Window",
                qualifying_activity_definition={
                    "min_attendance_rate": 75,
                    "event_kinds": ["attendance", "submission"],
                },
                window_start=win_start,
                window_end=win_end,
                status="reviewed",
                revision=2,
                closed_at=now - timedelta(hours=6),
                closed_by=DEMO_OPERATOR_ID,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()

        run_cohort_id = uid("run:bia-cohort-inv")
        run_case0_id = uid("run:bia-case0-brief")
        run_outcome_id = uid("run:bia-outcome-rev")

        session.add_all([
            AgentRun(
                id=run_cohort_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                capability="cohort_investigation",
                cohort_id=cohort_bia_id,
                case_id=None,
                trigger_revision=1,
                trigger_reference=str(fnd_bia_drop),
                configuration_id=cfg_bia_model_id,
                configuration_revision=1,
                configuration_hash=bia_model_hash,
                status="validated",
                queued_at=now - timedelta(days=20),
                started_at=now - timedelta(days=20) + timedelta(seconds=1),
                finished_at=now - timedelta(days=20) + timedelta(seconds=4),
            ),
            AgentRun(
                id=run_case0_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                capability="learner_case_preparation",
                cohort_id=None,
                case_id=uid("case:bia-0"),
                trigger_revision=2,
                trigger_reference=str(uid("case:bia-0")),
                configuration_id=cfg_bia_model_id,
                configuration_revision=1,
                configuration_hash=bia_model_hash,
                status="validated",
                queued_at=now - timedelta(days=11),
                started_at=now - timedelta(days=11) + timedelta(seconds=1),
                finished_at=now - timedelta(days=11) + timedelta(seconds=3),
            ),
            AgentRun(
                id=run_outcome_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                capability="outcome_review",
                cohort_id=cohort_bia_id,
                case_id=None,
                trigger_revision=2,
                trigger_reference=str(win_bia_id),
                configuration_id=cfg_bia_model_id,
                configuration_revision=1,
                configuration_hash=bia_model_hash,
                status="validated",
                queued_at=now - timedelta(hours=6),
                started_at=now - timedelta(hours=6) + timedelta(seconds=1),
                finished_at=now - timedelta(hours=6) + timedelta(seconds=4),
            ),
        ])
        session.flush()

        session.add_all([
            AgentRunResult(
                id=uid("res:bia-cohort-inv"),
                institution_id=INST_ID,
                agent_run_id=run_cohort_id,
                provider="verification-mock",
                deployment="verification-mock-v1",
                explanation={
                    "summary": "Eight Batch 14 learners experienced attendance below 75% and delayed Week 4 capstone lab uploads; four already hold open or resolved support cases while three require counselor review.",
                    "reasons": [
                        "Verified CRM attendance signal recorded complete feed coverage across Batch 14.",
                        "Weekend DoubtBuster refresher overlap correlated with missed lab submission milestones.",
                    ],
                    "confidence_note": "Non-authoritative explanation verified against deterministic cohort membership snapshot rev #1 (verification-mock).",
                },
            ),
            AgentRunResult(
                id=uid("res:bia-case0-brief"),
                institution_id=INST_ID,
                agent_run_id=run_case0_id,
                provider="verification-mock",
                deployment="verification-mock-v1",
                explanation={
                    "summary": "Attendance recovered from 42.0% to 64.0% after initial advisor outreach; next Week 6 capstone check-in scheduled with Aarav Mehta.",
                    "reasons": [
                        "LearningEventRevision #1 recorded 42.0% attendance and 3 missed submissions prior to outreach.",
                        "Outreach consent is granted (synthetic_outreach) with verified post-outreach milestone check-in scheduled.",
                    ],
                    "confidence_note": "Grounded strictly in verified Case #0 rev #2 and LearningEventRevision records (non-authoritative brief).",
                },
            ),
            AgentRunResult(
                id=uid("res:bia-outcome-rev"),
                institution_id=INST_ID,
                agent_run_id=run_outcome_id,
                provider="verification-mock",
                deployment="verification-mock-v1",
                explanation={
                    "summary": "Across 12 verified-coverage BIA Batch 14 learners in this closed window, 9 confirmed support contacts were delivered (75.0% reach rate) and 6 observed post-support re-engagements were recorded (50.0% observed rate). Two partial/incomplete feed observations were excluded cleanly from denominators.",
                    "reasons": [
                        "Denominator strictly includes complete-coverage observations only.",
                        "Observed re-engagement reflects qualifying attendance/submission events without claiming causal attribution.",
                    ],
                    "confidence_note": "Observational non-causal summary derived from deterministic window aggregation (verification-mock).",
                },
            ),
        ])
        session.flush()

        session.add(
            CaseBrief(
                id=uid("brief:bia-case0"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                case_id=uid("case:bia-0"),
                agent_run_id=run_case0_id,
                case_revision=2,
                generation_mode="provider_explained",
                brief_content={
                    "provider_explanation": {
                        "summary": "Attendance recovered from 42.0% to 64.0% after initial advisor outreach; next Week 6 capstone check-in scheduled with Aarav Mehta.",
                        "reasons": [
                            "Baseline LearningEventRevision #1 recorded 42.0% attendance and 3 missed submissions.",
                            "Learner completed mentor check-in and submitted capstone draft.",
                        ],
                        "confidence_note": "Generated by verification-mock and verified against immutable record revisions.",
                    },
                    "case_history": [
                        {"revision": 1, "event_type": "case_created", "from_status": None, "to_status": "new", "reason": "Attendance signal surfaced"},
                        {"revision": 2, "event_type": "intervention_dispatched", "from_status": "assigned", "to_status": "in_progress", "reason": "Mentor check-in delivered"},
                    ],
                    "learning_evidence": [
                        {"kind": "attendance", "revision": 1, "attendance_rate": 42.0, "missed_submissions": 3},
                        {"revision": 2, "attendance_rate": 64.0, "missed_submissions": 1, "kind": "attendance"},
                    ],
                    "evidence_gaps": [],
                    "limitations": [
                        "Non-authoritative brief; advisor owns all case decisions and follow-up outcomes."
                    ],
                },
                evidence_refs=[
                    {"source_type": "learning_event_revision", "source_id": str(le_bia0_rev1_id), "revision": 1},
                    {"source_type": "learning_event_revision", "source_id": str(le_bia0_rev2_id), "revision": 2},
                    {"source_type": "learning_event_revision", "source_id": str(le_bia0_rev3_id), "revision": 3},
                ],
            )
        )
        session.flush()

        # 10. Proposals, Human Approvals, ActionCommands, Interventions & OutcomeObservations
        # A) BIA Batch 14 Approved Campaign (12 complete learners: 9 delivered, 6 re-engaged, 7 responded + 2 inadequate excluded)
        prop_bia_id = uid("prop:bia-campaign")
        app_bia_id = uid("app:bia-campaign")
        cmd_bia_id = uid("cmd:bia-campaign")
        prop_bia_content = {"playbook_key": "missed_milestone_check_in", "outreach_config_revision": 1}

        session.add(
            Proposal(
                id=prop_bia_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                kind="intervention_plan",
                revision=1,
                status="approved",
                content=prop_bia_content,
                content_hash=stable_hash(prop_bia_content),
                finding_id=fnd_bia_drop,
                finding_revision=1,
                configuration_revision=1,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ProposalApproval(
                id=app_bia_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                proposal_id=prop_bia_id,
                proposal_revision=1,
                proposal_content=prop_bia_content,
                content_hash=stable_hash(prop_bia_content),
                finding_id=fnd_bia_drop,
                finding_revision=1,
                configuration_revision=1,
                approver_id=DEMO_OPERATOR_ID,
                approved_at=now - timedelta(days=18),
                correlation_id=uid("corr:app:bia"),
            )
        )
        session.flush()
        session.add(
            ActionCommand(
                id=cmd_bia_id,
                institution_id=INST_ID,
                program_id=prog_bia_id,
                approval_id=app_bia_id,
                proposal_id=prop_bia_id,
                proposal_revision=1,
                command_key="cmd-bia-batch14-001",
                command_type="intervention_outreach",
                status="completed",
                content_hash=stable_hash(prop_bia_content),
                playbook_key="missed_milestone_check_in",
                channel="synthetic_outreach",
                template_version="p4-v1",
                outreach_config_revision=1,
                created_by=DEMO_OPERATOR_ID,
                correlation_id=uid("corr:cmd:bia"),
            )
        )
        session.flush()

        for idx in range(14):
            eid = bia_enrollments[idx]
            case_ref = uid(f"case:bia-{idx}") if idx < 5 else None
            session.add(
                ProposalApprovalTarget(
                    id=uid(f"apptgt:bia:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_bia_id,
                    approval_id=app_bia_id,
                    enrollment_id=eid,
                    finding_id=fnd_bia_drop if idx < 8 else None,
                    finding_revision=1 if idx < 8 else None,
                )
            )
            session.flush()

            iv_id = uid(f"iv:bia:{idx}")
            is_complete = idx < 12
            delivered = is_complete and idx < 9
            delivery_status = "delivered" if delivered else "cancelled"
            session.add(
                Intervention(
                    id=iv_id,
                    institution_id=INST_ID,
                    program_id=prog_bia_id,
                    approval_id=app_bia_id,
                    enrollment_id=eid,
                    case_id=case_ref,
                    intervention_type="academic_follow_up",
                    consent_status="pending" if idx == 11 else "granted",
                    delivery_status=delivery_status,
                    provider_correlation_id=f"synth-bia-corr-{idx+1:02d}" if delivered else None,
                    delivered_at=now - timedelta(days=17) if delivered else None,
                )
            )
            session.flush()

            if idx < 4:
                tgt_id = uid(f"cmdtgt:bia:{idx}")
                session.add(
                    ActionCommandTarget(
                        id=tgt_id,
                        institution_id=INST_ID,
                        program_id=prog_bia_id,
                        command_id=cmd_bia_id,
                        approval_id=app_bia_id,
                        enrollment_id=eid,
                        case_id=case_ref,
                        target_team_id="bia-campus-success",
                        target_assignee_id=str(COUNSELOR_AARAV_ID),
                        playbook_key="missed_milestone_check_in",
                        channel="synthetic_outreach",
                        execution_status="confirmed",
                        attempt_count=1,
                        provider_idempotency_key=f"pid-bia-{idx}",
                        provider_correlation_id=f"synth-bia-corr-{idx+1:02d}",
                        intervention_id=iv_id,
                        executed_at=now - timedelta(days=17),
                    )
                )
                session.flush()
                if idx == 0:
                    session.add(
                        InterventionDeliveryAttempt(
                            id=uid("att:bia:0"),
                            institution_id=INST_ID,
                            program_id=prog_bia_id,
                            command_id=cmd_bia_id,
                            command_target_id=tgt_id,
                            intervention_id=iv_id,
                            attempt_number=1,
                            phase="confirmed",
                            provider_idempotency_key="pid-bia-0",
                            provider_correlation_id="synth-bia-corr-01",
                            safe_detail={"status": "delivered"},
                            correlation_id=uid("corr:att:bia:0"),
                        )
                    )

            if is_complete:
                reengaged = idx < 6
                responded = idx < 7
                session.add(
                    OutcomeObservation(
                        id=uid(f"obs:bia:{idx}"),
                        institution_id=INST_ID,
                        program_id=prog_bia_id,
                        intervention_id=iv_id,
                        observation_type="re_engagement",
                        window_start=win_start,
                        window_end=win_end,
                        coverage_status="complete",
                        eligible_event_count=2,
                        qualifying_event_count=2 if reengaged else 0,
                        measured_value={"reengaged": reengaged, "responded": responded},
                        evidence={"source": "bia_crm_lms_synthetic_window"},
                        observed_at=now - timedelta(days=2),
                    )
                )
            else:
                cov = "partial" if idx == 12 else "incomplete"
                session.add(
                    OutcomeObservation(
                        id=uid(f"obs:bia:{idx}"),
                        institution_id=INST_ID,
                        program_id=prog_bia_id,
                        intervention_id=iv_id,
                        observation_type="re_engagement",
                        window_start=win_start,
                        window_end=win_end,
                        coverage_status=cov,
                        eligible_event_count=1,
                        qualifying_event_count=1,
                        measured_value={"reengaged": True, "responded": True},
                        evidence={"exclusion": f"missing_baseline_{cov}"},
                        observed_at=now - timedelta(days=2),
                    )
                )

        # B) Knoa Labs Campaign (8 complete learners: 5 delivered, 4 responded, 3 re-engaged + 1 unknown_delivery held)
        prop_knoa_id = uid("prop:knoa-campaign")
        app_knoa_id = uid("app:knoa-campaign")
        cmd_knoa_id = uid("cmd:knoa-campaign")
        prop_knoa_content = {"playbook_key": "missed_milestone_check_in", "outreach_config_revision": 1}

        session.add(
            Proposal(
                id=prop_knoa_id,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                kind="intervention_plan",
                revision=1,
                status="approved",
                content=prop_knoa_content,
                content_hash=stable_hash(prop_knoa_content),
                finding_id=fnd_knoa_lab,
                finding_revision=1,
                configuration_revision=1,
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()
        session.add(
            ProposalApproval(
                id=app_knoa_id,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                proposal_id=prop_knoa_id,
                proposal_revision=1,
                proposal_content=prop_knoa_content,
                content_hash=stable_hash(prop_knoa_content),
                finding_id=fnd_knoa_lab,
                finding_revision=1,
                configuration_revision=1,
                approver_id=DEMO_OPERATOR_ID,
                approved_at=now - timedelta(days=4),
                correlation_id=uid("corr:app:knoa"),
            )
        )
        session.flush()
        session.add(
            ActionCommand(
                id=cmd_knoa_id,
                institution_id=INST_ID,
                program_id=prog_knoa_id,
                approval_id=app_knoa_id,
                proposal_id=prop_knoa_id,
                proposal_revision=1,
                command_key="cmd-knoa-c04-001",
                command_type="intervention_outreach",
                status="unknown_reconciliation",
                content_hash=stable_hash(prop_knoa_content),
                playbook_key="missed_milestone_check_in",
                channel="synthetic_outreach",
                template_version="p4-v1",
                outreach_config_revision=1,
                created_by=DEMO_OPERATOR_ID,
                correlation_id=uid("corr:cmd:knoa"),
            )
        )
        session.flush()

        for idx in range(8):
            eid = knoa_enrollments[idx]
            case_ref = uid(f"case:knoa-{idx}") if idx < 2 else None
            session.add(
                ProposalApprovalTarget(
                    id=uid(f"apptgt:knoa:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_knoa_id,
                    approval_id=app_knoa_id,
                    enrollment_id=eid,
                    finding_id=fnd_knoa_lab if idx < 5 else None,
                    finding_revision=1 if idx < 5 else None,
                )
            )
            session.flush()

            iv_id = uid(f"iv:knoa:{idx}")
            if idx in (0, 2, 3, 4, 5):
                del_status = "delivered"
            elif idx == 1:
                del_status = "unknown"
            else:
                del_status = "cancelled"

            session.add(
                Intervention(
                    id=iv_id,
                    institution_id=INST_ID,
                    program_id=prog_knoa_id,
                    approval_id=app_knoa_id,
                    enrollment_id=eid,
                    case_id=case_ref,
                    intervention_type="academic_follow_up",
                    consent_status="granted",
                    delivery_status=del_status,
                    provider_correlation_id=(
                        f"synth-knoa-corr-{idx+1:02d}"
                        if del_status in ("delivered", "unknown")
                        else None
                    ),
                    delivered_at=now - timedelta(days=3) if del_status == "delivered" else None,
                )
            )
            session.flush()

            if idx == 1:
                session.add(
                    ActionCommandTarget(
                        id=uid("cmdtgt:knoa:unknown1"),
                        institution_id=INST_ID,
                        program_id=prog_knoa_id,
                        command_id=cmd_knoa_id,
                        approval_id=app_knoa_id,
                        enrollment_id=eid,
                        case_id=case_ref,
                        target_team_id="knoa-tech-mentors",
                        target_assignee_id=str(COUNSELOR_PRIYA_ID),
                        playbook_key="missed_milestone_check_in",
                        channel="synthetic_outreach",
                        execution_status="unknown_delivery",
                        attempt_count=1,
                        provider_idempotency_key="pid-knoa-1",
                        provider_correlation_id="synth-knoa-corr-02",
                        intervention_id=iv_id,
                        failure_code="webhook_delivery_ack_timeout",
                        executed_at=now - timedelta(days=3),
                    )
                )

            reengaged = idx < 3
            responded = idx < 4
            session.add(
                OutcomeObservation(
                    id=uid(f"obs:knoa:{idx}"),
                    institution_id=INST_ID,
                    program_id=prog_knoa_id,
                    intervention_id=iv_id,
                    observation_type="re_engagement",
                    window_start=win_start,
                    window_end=win_end,
                    coverage_status="complete",
                    eligible_event_count=2,
                    qualifying_event_count=2 if reengaged else 0,
                    measured_value={"reengaged": reengaged, "responded": responded},
                    evidence={"source": "knoa_lms_lab_synthetic_window"},
                    observed_at=now - timedelta(days=2),
                )
            )

        # C) Open Draft Proposal waiting in Team Workload -> Proposals Queue (BIA Batch 14 rebalancing)
        draft_prop_content = {
            "kind": "bulk_assignment",
            "playbook_key": "counselor_assignment_check_in",
            "outreach_config_revision": 1,
            "targets": [
                {
                    "enrollment_id": str(bia_enrollments[3]),
                    "case_id": str(uid("case:bia-3")),
                    "target_team_id": "bia-campus-success",
                    "target_assignee_id": str(COUNSELOR_AARAV_ID),
                    "include_outreach": False,
                },
                {
                    "enrollment_id": str(bia_enrollments[2]),
                    "case_id": str(uid("case:bia-2")),
                    "target_team_id": "bia-campus-success",
                    "target_assignee_id": str(COUNSELOR_AARAV_ID),
                    "include_outreach": True,
                },
            ],
        }
        session.add(
            Proposal(
                id=uid("prop:bia-pending-draft"),
                institution_id=INST_ID,
                program_id=prog_bia_id,
                kind="bulk_assignment",
                revision=1,
                status="draft",
                content=draft_prop_content,
                content_hash=stable_hash(draft_prop_content),
                finding_id=fnd_bia_cap,
                finding_revision=1,
                configuration_revision=1,
                expires_at=now + timedelta(days=7),
                created_by=DEMO_OPERATOR_ID,
            )
        )
        session.flush()

    bia_out = resolve_active_outreach_configuration(session, institution_id=INST_ID, program_id=prog_bia_id)
    knoa_out = resolve_active_outreach_configuration(session, institution_id=INST_ID, program_id=prog_knoa_id)
    return {
        "institution_id": str(INST_ID),
        "institution_name": "BIA & Knoa Labs Showcase [SYNTHETIC DEMO]",
        "mode": "fresh_seed",
        "outreach_active": {"bia": bia_out is not None, "knoa": knoa_out is not None},
        "programs": [
            {"id": str(prog_bia_id), "name": "BIA Data Science & GenAI Diploma"},
            {"id": str(prog_knoa_id), "name": "Knoa Agentic AI & QA Track"},
        ],
        "learners": 22,
        "complete_coverage_learners": 20,
        "confirmed_contacts": 14,
        "responses_recorded": 11,
        "observed_reengagements": 9,
        "inadequate_coverage_excluded": 2,
        "unknown_deliveries_held": 1,
    }


if __name__ == "__main__":
    summary = seed_showcase()
    print(json.dumps(summary, indent=2))

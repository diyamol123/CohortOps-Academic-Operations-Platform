"""Set 04 P3 acceptance verification tests (V-03.1, V-03.2, V-03.3).

Uses mocked provider outputs only (no live external provider calls).
"""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.models.agent_run import AgentRun
from backend.app.models.agent_run_results import AgentRunResult
from backend.app.models.c02_controls import ConnectorRefreshRun, WorkloadQuotaPolicy
from backend.app.models.case_briefs import CaseBrief
from backend.app.models.cases import CaseEvent, SupportCase
from backend.app.models.findings import Finding, FindingMembership, FindingRevision
from backend.app.models.learners import Enrollment, Learner
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.p2_monitoring import SupportPolicyRun
from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
from backend.app.models.signals import Signal
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user
from backend.app.services.agent_run_service import (
    AgentRunSubjectNotFound,
    enqueue_agent_run,
)
from backend.app.services.case_brief_service import prepare_case_brief
from backend.app.services.case_service import apply_case_action, create_support_case
from backend.app.services.configuration_service import (
    _content_hash,
    approve_model_provider,
    create_configuration,
    publish_configuration,
    rollback_configuration,
    test_configuration as run_configuration_test,
    update_draft,
)
from backend.app.services.finding_generation_service import (
    FindingGenerationNotFound,
    generate_findings_from_policy_run,
)
from backend.app.services.policy_service import DEFAULT_POLICY
from backend.app.services.scope_service import resolve_effective_access
from backend.app.workers import p3_agent_run_worker as worker
from backend.app.workers import p3_runtime_worker as runtime_worker


@pytest.fixture
def p3_acceptance_context(monkeypatch):
    factory = get_session_factory()

    institution_id = uuid4()
    other_institution_id = uuid4()
    program_id = uuid4()
    other_program_id = uuid4()
    cohort12_id = uuid4()
    cohort13_id = uuid4()

    admin_id = uuid4()
    manager_id = uuid4()
    cohort13_viewer_id = uuid4()
    outsider_id = uuid4()

    issuer = "https://p3-acceptance.example"
    secret_name = "p3-acceptance-key"
    monkeypatch.setenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_P3_ACCEPTANCE_KEY",
        "mock-acceptance-credential",
    )

    with factory.begin() as session:
        session.add_all([
            Institution(
                id=institution_id,
                name="Northbridge Acceptance Institution",
                code=f"NBA-{uuid4().hex[:8]}",
            ),
            Institution(
                id=other_institution_id,
                name="Other Acceptance Institution",
                code=f"OBA-{uuid4().hex[:8]}",
            ),
        ])
        session.flush()

        session.add_all([
            Program(
                id=program_id,
                institution_id=institution_id,
                name="Data Analytics",
                code=f"DA-{uuid4().hex[:8]}",
            ),
            Program(
                id=other_program_id,
                institution_id=institution_id,
                name="Software Engineering",
                code=f"SE-{uuid4().hex[:8]}",
            ),
        ])
        session.flush()

        session.add_all([
            Cohort(
                id=cohort12_id,
                institution_id=institution_id,
                program_id=program_id,
                name="Cohort 12",
                academic_year="2026-2027",
                code=f"C12-{uuid4().hex[:8]}",
                revision=1,
            ),
            Cohort(
                id=cohort13_id,
                institution_id=institution_id,
                program_id=program_id,
                name="Cohort 13",
                academic_year="2026-2027",
                code=f"C13-{uuid4().hex[:8]}",
                revision=1,
            ),
        ])
        session.add_all([
            UserIdentity(id=admin_id, issuer=issuer, subject=f"admin-{admin_id}"),
            UserIdentity(id=manager_id, issuer=issuer, subject=f"mgr-{manager_id}"),
            UserIdentity(
                id=cohort13_viewer_id, issuer=issuer, subject=f"c13-{cohort13_viewer_id}"
            ),
            UserIdentity(id=outsider_id, issuer=issuer, subject=f"out-{outsider_id}"),
        ])
        session.flush()

        session.add_all([
            AccessGrant(
                institution_id=institution_id,
                user_id=admin_id,
                program_id=program_id,
                role="configuration_administrator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=manager_id,
                program_id=program_id,
                role="program_owner",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=manager_id,
                program_id=program_id,
                role="academic_operations_manager",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=manager_id,
                program_id=program_id,
                role="counselor",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=cohort13_viewer_id,
                program_id=program_id,
                cohort_id=cohort13_id,
                role="program_owner",
                status="active",
                revision=1,
            ),
            WorkloadQuotaPolicy(
                institution_id=institution_id,
                workload_key="p3_cohort_investigation",
                max_units=10,
                window_seconds=3600,
                enabled=True,
                revision=1,
            ),
            WorkloadQuotaPolicy(
                institution_id=institution_id,
                workload_key="p3_learner_case_preparation",
                max_units=10,
                window_seconds=3600,
                enabled=True,
                revision=1,
            ),
        ])

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    original = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedPrincipal(
        user_id=manager_id, issuer=issuer, subject=f"mgr-{manager_id}"
    )

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "factory": factory,
                "issuer": issuer,
                "institution_id": institution_id,
                "other_institution_id": other_institution_id,
                "program_id": program_id,
                "other_program_id": other_program_id,
                "cohort12_id": cohort12_id,
                "cohort13_id": cohort13_id,
                "admin_id": admin_id,
                "manager_id": manager_id,
                "cohort13_viewer_id": cohort13_viewer_id,
                "outsider_id": outsider_id,
                "secret_name": secret_name,
            }
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)


def _setup_model_profile(ctx, *, enabled=True, approve=True, publish=True):
    factory = ctx["factory"]
    institution_id = ctx["institution_id"]
    program_id = ctx["program_id"]
    admin_id = ctx["admin_id"]

    base = {
        "provider": "gemini",
        "deployment": "gemini-test-model",
        "enabled": False,
        "allowed_capabilities": [
            "cohort_investigation",
            "learner_case_preparation",
        ],
        "program_scope": str(program_id),
        "data_categories": [
            "cohort_metrics",
            "cohort_membership",
            "case_history",
            "activity_timeline",
        ],
        "timeout_seconds": 15,
        "max_tool_calls": 3,
        "max_context_items": 50,
    }

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        config, rev1 = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="model",
            content=base,
            credential_binding=f"secret-ref:{institution_id}:{ctx['secret_name']}",
        )
        config_id = config.id
        target_rev = rev1.revision
        if enabled:
            _, rev2 = update_draft(
                session,
                access=access,
                actor_id=admin_id,
                configuration_id=config_id,
                expected_revision=rev1.revision,
                content={**base, "enabled": True},
                preserve_credential_binding=True,
            )
            target_rev = rev2.revision

        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=config_id,
            expected_revision=target_rev,
        )
        if enabled and approve:
            approve_model_provider(
                session,
                access=access,
                actor_id=admin_id,
                configuration_id=config_id,
                expected_revision=target_rev,
            )
        if publish:
            publish_configuration(
                session,
                access=access,
                actor_id=admin_id,
                configuration_id=config_id,
                expected_revision=target_rev,
            )

    return config_id, rev1.revision, target_rev


def _seed_cohort12_34_13_21_finding(ctx):
    """Create 40 enrollments in Cohort 12: 34 affected (13 open cases, 21 without)."""
    factory = ctx["factory"]
    institution_id = ctx["institution_id"]
    program_id = ctx["program_id"]
    cohort12_id = ctx["cohort12_id"]
    admin_id = ctx["admin_id"]

    with factory.begin() as session:
        access = resolve_effective_access(
            session, user_id=admin_id, institution_id=institution_id
        )
        policy_cfg, policy_rev = create_configuration(
            session,
            access=access,
            actor_id=admin_id,
            institution_id=institution_id,
            program_id=program_id,
            kind="policy",
            content=deepcopy(DEFAULT_POLICY),
        )
        run_configuration_test(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=policy_cfg.id,
            expected_revision=policy_rev.revision,
        )
        publish_configuration(
            session,
            access=access,
            actor_id=admin_id,
            configuration_id=policy_cfg.id,
            expected_revision=policy_rev.revision,
        )

        connector = Connector(
            id=uuid4(),
            institution_id=institution_id,
            program_id=program_id,
            connector_key=f"nb-lms-{uuid4().hex[:8]}",
            name="Northbridge LMS",
            status="active",
            revision=1,
        )
        session.add(connector)
        session.flush()

        refresh = ConnectorRefreshRun(
            id=uuid4(),
            institution_id=institution_id,
            connector_id=connector.id,
            requested_by=admin_id,
            status="succeeded",
            source_watermark="nb-cohort12-wm-01",
            started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
        )
        session.add(refresh)
        session.flush()

        affected_enrollments = []
        revision_ids = []
        now = datetime.now(timezone.utc)

        for idx in range(40):
            learner_id = uuid4()
            enrollment_id = uuid4()
            le_id = uuid4()
            ler_id = uuid4()
            is_affected = idx < 34

            session.add(Learner(id=learner_id, institution_id=institution_id))
            session.flush()
            session.add(
                Enrollment(
                    id=enrollment_id,
                    institution_id=institution_id,
                    learner_id=learner_id,
                    program_id=program_id,
                    cohort_id=cohort12_id,
                    start_at=now,
                )
            )
            session.flush()
            session.add(
                LearningEvent(
                    id=le_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    connector_id=connector.id,
                    enrollment_id=enrollment_id,
                    external_event_id=f"c12-ev-{idx}-{uuid4().hex[:6]}",
                    latest_revision=1,
                )
            )
            session.flush()
            session.add(
                LearningEventRevision(
                    id=ler_id,
                    institution_id=institution_id,
                    learning_event_id=le_id,
                    revision=1,
                    kind="milestone",
                    occurred_at=now,
                    attendance_rate=64.0 if is_affected else 94.0,
                    missed_submissions=2 if is_affected else 0,
                )
            )
            revision_ids.append(ler_id)
            if is_affected:
                affected_enrollments.append(enrollment_id)

        session.flush()

        opened_cases = []
        for idx in range(13):
            case = create_support_case(
                session,
                institution_id=institution_id,
                program_id=program_id,
                enrollment_id=affected_enrollments[idx],
                concern="Two consecutive missed milestones",
            )
            opened_cases.append(case.id)

        policy_run = SupportPolicyRun(
            id=uuid4(),
            institution_id=institution_id,
            program_id=program_id,
            configuration_id=policy_cfg.id,
            configuration_revision=policy_rev.revision,
            refresh_run_id=refresh.id,
            status="completed",
            evaluated_count=40,
            affected_count=34,
            result_summary={
                "policy_content_hash": _content_hash(DEFAULT_POLICY),
                "source_event_revision_ids": [str(r) for r in revision_ids],
                "cases_created": 0,
            },
            started_at=now,
            completed_at=now,
        )
        session.add(policy_run)
        session.flush()

        gen = generate_findings_from_policy_run(
            session,
            institution_id=institution_id,
            program_id=program_id,
            policy_run_id=policy_run.id,
        )
        finding_id = UUID(gen["findings"][0]["finding_id"])
        signal_id = UUID(gen["findings"][0]["signal_id"])

        # Assign one of the 13 open cases to trigger learner_case_preparation.
        target_case_id = opened_cases[0]
        apply_case_action(
            session,
            case_id=target_case_id,
            institution_id=institution_id,
            program_id=program_id,
            expected_revision=1,
            action="assign",
            actor_id=str(ctx["manager_id"]),
            assignee_id=str(ctx["manager_id"]),
        )

    return {
        "finding_id": finding_id,
        "signal_id": signal_id,
        "target_case_id": target_case_id,
        "affected_enrollments": affected_enrollments,
    }


def test_v03_1_34_affected_13_open_cases_21_without_and_case_brief(
    p3_acceptance_context, monkeypatch
):
    """V-03.1: Normal cohort 34/13/21 finding drill-down + case brief with citations."""
    ctx = p3_acceptance_context
    client = ctx["client"]
    factory = ctx["factory"]
    institution_id = ctx["institution_id"]
    program_id = ctx["program_id"]

    _setup_model_profile(ctx, enabled=True, approve=True, publish=True)
    seeded = _seed_cohort12_34_13_21_finding(ctx)

    captured_tool_traces = []

    def mocked_v03_1_provider(**kwargs):
        facts = kwargs["facts"]
        captured_tool_traces.append((kwargs["capability"], facts.get("tool_trace", [])))
        if kwargs["capability"] == "cohort_investigation":
            assert facts["cohort_membership_summary"]["affected_enrollments"] == 34
            assert facts["cohort_membership_summary"]["enrollments_with_open_cases"] == 13
            assert facts["cohort_membership_summary"]["enrollments_without_open_cases"] == 21
            return {
                "summary": "Cohort 12 has 34 affected learners: 13 with open cases and 21 without.",
                "reasons": [
                    "34 of 40 evaluated enrollments met missed milestone criteria.",
                    "21 affected enrollments currently have no open support case.",
                ],
                "confidence_note": "Grounded in scope-checked cohort metrics and membership.",
                "citations": [
                    {
                        "source_type": "cohort",
                        "source_id": str(ctx["cohort12_id"]),
                        "revision": 1,
                    },
                    {
                        "source_type": "signal",
                        "source_id": str(seeded["signal_id"]),
                        "revision": 1,
                    },
                    {
                        "source_type": "finding_revision",
                        "source_id": str(seeded["finding_id"]),
                        "revision": 1,
                    },
                ],
            }

        return {
            "summary": "Case assigned at revision 2 following two missed milestones.",
            "reasons": ["Case assigned to support staff for follow-up preparation."],
            "confidence_note": "Grounded strictly in case history.",
            "citations": [
                {
                    "source_type": "support_case",
                    "source_id": str(seeded["target_case_id"]),
                    "revision": 2,
                },
            ],
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", mocked_v03_1_provider)
    monkeypatch.setattr(
        runtime_worker,
        "recover_findings",
        lambda limit=50: {"selected": 0, "completed": 0, "failed": 0, "skipped": 0},
    )
    monkeypatch.setattr(runtime_worker, "get_session_factory", lambda: factory)

    cycle = runtime_worker.run_cycle()
    assert cycle["triggers_dispatched"] >= 2
    assert any(
        cap == "cohort_investigation"
        and [t["tool"] for t in trace] == ["read_cohort_metrics", "read_cohort_membership_summary"]
        for cap, trace in captured_tool_traces
    )

    with factory() as session:
        inst_runs = session.scalars(
            select(AgentRun).where(AgentRun.institution_id == institution_id)
        ).all()
        assert len(inst_runs) == 2
        assert all(r.status == "validated" for r in inst_runs)

    # Operations findings API reports exact 34/13/21 split and validated investigation.
    ops = client.get(
        "/api/v1/operations/findings",
        params={"institution_id": str(institution_id), "program_id": str(program_id)},
    )
    assert ops.status_code == 200, ops.text
    ops_items = ops.json()["items"]
    assert len(ops_items) == 1
    item = ops_items[0]
    assert item["finding_id"] == str(seeded["finding_id"])
    assert item["visible_affected_count"] == 34
    assert item["open_case_count"] == 13
    assert item["without_case_count"] == 21
    assert item["visibility_reduced"] is False
    assert item["investigation"]["status"] == "validated"
    assert item["investigation"]["provider_executed"] is True

    # Authorized drill-down returns the exact 34 affected enrollments (13 with open cases).
    drill = client.get(
        f"/api/v1/findings/{seeded['finding_id']}/members",
        params={"institution_id": str(institution_id), "revision": 1},
    )
    assert drill.status_code == 200, drill.text
    drill_data = drill.json()
    assert drill_data["visible_count"] == 34
    assert drill_data["visibility_reduced"] is False
    with_cases = [m for m in drill_data["members"] if m["existing_cases"]]
    without_cases = [m for m in drill_data["members"] if not m["existing_cases"]]
    assert len(with_cases) == 13
    assert len(without_cases) == 21

    # Case detail & brief endpoint returns grounded CaseBrief.
    case_detail = client.get(
        f"/api/v1/cases/{seeded['target_case_id']}",
        params={"institution_id": str(institution_id)},
    )
    assert case_detail.status_code == 200, case_detail.text
    briefs = case_detail.json()["briefs"]
    assert len(briefs) == 1
    assert briefs[0]["generation_mode"] == "provider_assisted"
    assert briefs[0]["provider_executed"] is True
    assert any(
        ref["source_type"] == "support_case"
        and ref["source_id"] == str(seeded["target_case_id"])
        for ref in briefs[0]["evidence_refs"]
    )

    # Cohort-13-only viewer must NOT see Cohort 12 finding or drill-down.
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedPrincipal(
        user_id=ctx["cohort13_viewer_id"],
        issuer=ctx["issuer"],
        subject=f"c13-{ctx['cohort13_viewer_id']}",
    )
    restricted_ops = client.get(
        "/api/v1/operations/findings",
        params={"institution_id": str(institution_id)},
    )
    assert restricted_ops.status_code == 200
    assert restricted_ops.json()["items"] == []
    restricted_drill = client.get(
        f"/api/v1/findings/{seeded['finding_id']}/members",
        params={"institution_id": str(institution_id), "revision": 1},
    )
    assert restricted_drill.status_code == 404


def test_v03_2_unsupported_citations_malformed_uuids_stale_and_cross_scope(
    p3_acceptance_context, monkeypatch
):
    """V-03.2: Unsupported citations, malformed UUIDs, stale case state, and cross-scope fail closed."""
    ctx = p3_acceptance_context
    client = ctx["client"]
    factory = ctx["factory"]
    institution_id = ctx["institution_id"]
    program_id = ctx["program_id"]

    config_id, _, _ = _setup_model_profile(ctx, enabled=True, approve=True, publish=True)
    seeded = _seed_cohort12_34_13_21_finding(ctx)

    # 1. Inject unsupported citation + malformed/out-of-scope UUID via mocked provider.
    fake_uuid = str(uuid4())

    def malicious_provider(**kwargs):
        if kwargs["capability"] == "cohort_investigation":
            return {
                "summary": "Claims unverified cohort evidence.",
                "reasons": ["Unsupported reference injected."],
                "confidence_note": "Test.",
                "citations": [
                    {
                        "source_type": "cohort",
                        "source_id": "not-a-valid-uuid",
                        "revision": 1,
                    }
                ],
            }
        return {
            "summary": f"Mentions out-of-scope UUID {fake_uuid} in prose.",
            "reasons": [],
            "confidence_note": "Test.",
            "citations": [],
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", malicious_provider)
    monkeypatch.setattr(
        runtime_worker,
        "recover_findings",
        lambda limit=50: {"selected": 0, "completed": 0, "failed": 0, "skipped": 0},
    )
    monkeypatch.setattr(runtime_worker, "get_session_factory", lambda: factory)

    cycle = runtime_worker.run_cycle()
    assert cycle["triggers_dispatched"] >= 2

    with factory() as session:
        runs = session.scalars(
            select(AgentRun).where(AgentRun.institution_id == institution_id)
        ).all()
        assert len(runs) == 2
        assert all(r.status == "fallback" for r in runs)
        assert all(r.failure_code == "unsupported_or_out_of_scope_citation" for r in runs)
        assert session.scalars(
            select(AgentRunResult).where(AgentRunResult.institution_id == institution_id)
        ).all() == []

        case_run = next(r for r in runs if r.capability == "learner_case_preparation")
        # Fallback run remains eligible for deterministic brief display.
        det_brief = prepare_case_brief(
            session,
            agent_run_id=case_run.id,
            institution_id=institution_id,
            program_id=program_id,
        )
        session.commit()
        assert det_brief.generation_mode == "deterministic"
        assert det_brief.brief_content["provider_executed"] is False

    # 2. Cross-scope rejection on enqueue & API lookup.
    with factory() as session:
        with pytest.raises(AgentRunSubjectNotFound):
            enqueue_agent_run(
                session,
                institution_id=institution_id,
                program_id=ctx["other_program_id"],
                capability="cohort_investigation",
                subject_id=ctx["cohort12_id"],
                expected_revision=1,
                trigger_reference=str(seeded["signal_id"]),
                configuration_id=config_id,
            )
        with pytest.raises(FindingGenerationNotFound):
            generate_findings_from_policy_run(
                session,
                institution_id=ctx["other_institution_id"],
                program_id=program_id,
                policy_run_id=uuid4(),
            )

    # 3. Stale case revision prevents new CaseBrief creation.
    with factory.begin() as session:
        stale_case = create_support_case(
            session,
            institution_id=institution_id,
            program_id=program_id,
            enrollment_id=seeded["affected_enrollments"][20],
            concern="V-03.2 stale revision brief check",
        )
        apply_case_action(
            session,
            case_id=stale_case.id,
            institution_id=institution_id,
            program_id=program_id,
            expected_revision=1,
            action="assign",
            actor_id=str(ctx["manager_id"]),
            assignee_id=str(ctx["manager_id"]),
        )
        assign_ev = session.scalar(
            select(CaseEvent).where(
                CaseEvent.case_id == stale_case.id, CaseEvent.event_type == "assign"
            )
        )
        stale_run = enqueue_agent_run(
            session,
            institution_id=institution_id,
            program_id=program_id,
            capability="learner_case_preparation",
            subject_id=stale_case.id,
            expected_revision=2,
            trigger_reference=str(assign_ev.id),
        )
        stale_run_id = stale_run.id
        # Advance case past revision 2 before brief preparation.
        apply_case_action(
            session,
            case_id=stale_case.id,
            institution_id=institution_id,
            program_id=program_id,
            expected_revision=2,
            action="start",
            actor_id=str(ctx["manager_id"]),
        )

    stale_resp = client.post(
        f"/api/v1/agent-runs/{stale_run_id}/case-brief",
        params={"institution_id": str(institution_id), "program_id": str(program_id)},
    )
    assert stale_resp.status_code == 409

    # Running dispatcher after stale_case advanced marks the obsolete outbox row failed
    # instead of poisoning subsequent dispatch cycles.
    runtime_worker.run_cycle()
    with factory() as session:
        stale_outbox = session.scalar(
            select(P3TriggerOutbox).where(
                P3TriggerOutbox.case_id == stale_case.id
            )
        )
        assert stale_outbox is not None
        assert stale_outbox.status == "failed"
        assert stale_outbox.defer_reason == "stale_subject_revision"


def test_v03_3_publish_rollback_disablement_and_in_flight_revocation(
    p3_acceptance_context, monkeypatch
):
    """V-03.3: Rollback draft cannot publish untested; mid-run revocation blocks persistence while queues stay usable."""
    ctx = p3_acceptance_context
    client = ctx["client"]
    factory = ctx["factory"]
    institution_id = ctx["institution_id"]
    program_id = ctx["program_id"]

    config_id, rev1_num, rev2_num = _setup_model_profile(
        ctx, enabled=True, approve=True, publish=True
    )
    seeded = _seed_cohort12_34_13_21_finding(ctx)

    # Switch to admin identity to test API rollback & mid-run revocation.
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedPrincipal(
        user_id=ctx["admin_id"],
        issuer=ctx["issuer"],
        subject=f"admin-{ctx['admin_id']}",
    )

    # Rollback to disabled rev 1 creates untested draft rev 3; publish fails 409.
    rb_resp = client.post(
        f"/api/v1/configurations/{config_id}/rollback",
        json={"expected_revision": rev2_num, "target_revision": rev1_num},
    )
    assert rb_resp.status_code == 200, rb_resp.text
    rev3_num = rb_resp.json()["revision"]

    invalid_pub = client.post(
        f"/api/v1/configurations/{config_id}/publish",
        json={"expected_revision": rev3_num},
    )
    assert invalid_pub.status_code == 409

    # Test rev 3 (disabled) succeeds, but disabled profile cannot receive provider approval.
    assert client.post(
        f"/api/v1/configurations/{config_id}/test",
        json={"expected_revision": rev3_num},
    ).status_code == 200
    assert client.post(
        f"/api/v1/configurations/{config_id}/provider-approval",
        json={"expected_revision": rev3_num},
    ).status_code == 409

    # While published rev 2 runs in worker, revoke provider mid-flight via HTTP API.
    def revoke_mid_run(**kwargs):
        resp = client.post(
            f"/api/v1/configurations/{config_id}/provider-revocation",
            json={
                "expected_revision": rev2_num,
                "reason": "V-03.3 live operator disablement during run",
            },
        )
        assert resp.status_code == 200, resp.text
        return {
            "summary": "Unapproved result during mid-run revocation.",
            "reasons": [],
            "confidence_note": "Must be rejected.",
        }

    monkeypatch.setattr(worker, "generate_p3_explanation", revoke_mid_run)
    monkeypatch.setattr(
        runtime_worker,
        "recover_findings",
        lambda limit=50: {"selected": 0, "completed": 0, "failed": 0, "skipped": 0},
    )
    monkeypatch.setattr(runtime_worker, "get_session_factory", lambda: factory)

    cycle = runtime_worker.run_cycle()
    # First run enters provider -> revokes mid-call -> fallback; second run fails pre-call -> fallback.
    assert cycle["triggers_dispatched"] >= 2

    with factory() as session:
        v03_3_runs = session.scalars(
            select(AgentRun).where(AgentRun.institution_id == institution_id)
        ).all()
        assert len(v03_3_runs) == 2
        assert all(r.status == "fallback" for r in v03_3_runs)

    audit_events = client.get(f"/api/v1/configurations/{config_id}/events")
    assert audit_events.status_code == 200
    actions = [ev["action"] for ev in audit_events.json()["items"]]
    assert "provider_approved" in actions
    assert "published" in actions
    assert "rollback" in actions
    assert "provider_revoked" in actions

    # Staff queues and deterministic workflows remain fully usable after disablement.
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedPrincipal(
        user_id=ctx["manager_id"],
        issuer=ctx["issuer"],
        subject=f"mgr-{ctx['manager_id']}",
    )
    new_case = client.post(
        "/api/v1/cases",
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "enrollment_id": str(seeded["affected_enrollments"][19]),
            "concern": "Post-revocation retained queue test",
        },
        headers={"Idempotency-Key": "v03-3-post-revocation-case"},
    )
    assert new_case.status_code == 201, new_case.text

    # Deterministic brief works on the fallback case-prep run.
    with factory() as session:
        case_prep_run = session.scalar(
            select(AgentRun).where(
                AgentRun.institution_id == institution_id,
                AgentRun.capability == "learner_case_preparation",
            )
        )
        assert case_prep_run is not None
        assert case_prep_run.status == "fallback"

    brief_resp = client.post(
        f"/api/v1/agent-runs/{case_prep_run.id}/case-brief",
        params={"institution_id": str(institution_id), "program_id": str(program_id)},
    )
    assert brief_resp.status_code == 201, brief_resp.text
    assert brief_resp.json()["generation_mode"] == "deterministic"
    assert brief_resp.json()["provider_executed"] is False

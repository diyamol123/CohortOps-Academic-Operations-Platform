"""Integration tests for institution-scoped C02 operational controls."""

from uuid import uuid4
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, select

from backend.app.db.session import get_session_factory
from backend.app.models.access import AccessGrant, AccessGrantEvent, UserIdentity
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.models.c02_controls import (
    ConnectorRefreshRun,
    IdentityReconciliationProposal,
    WorkloadQuotaPolicy,
    WorkloadQuotaUsage,
)
from backend.app.models.learners import Learner, Enrollment, LearnerSourceAlias
from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
    ConfigurationEvent,
)
from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorQuarantineRecord,
    ConnectorFeedHealth,
    SupportPolicyRun,
)
from backend.app.services.scope_service import resolve_effective_access
from backend.app.services.access_service import (
    AccessDenied,
    create_access_grant,
    revoke_access_grant,
)
from backend.app.services.configuration_service import (
    create_configuration,
    test_configuration as run_configuration_test,
    publish_configuration,
)
from backend.app.services.c02_control_service import (
    create_quota_policy,
    consume_workload_quota,
    queue_connector_refresh,
    claim_connector_refresh,
    create_identity_reconciliation_proposal,
    decide_identity_reconciliation,
)


@pytest.fixture
def c02_context():
    factory = get_session_factory()

    institution_id = uuid4()
    other_institution_id = uuid4()
    program_id = uuid4()
    other_program_id = uuid4()

    identities = {
        name: uuid4()
        for name in (
            "config_admin",
            "scoped_admin",
            "operator",
            "access_admin",
            "source",
            "candidate",
        )
    }

    with factory.begin() as session:
        session.add_all([
            Institution(
                id=institution_id,
                name="C02 Test Institution",
                code=f"C02-{uuid4().hex[:10]}",
            ),
            Institution(
                id=other_institution_id,
                name="C02 Other Institution",
                code=f"C02O-{uuid4().hex[:9]}",
            ),
        ])
        session.flush()

        session.add_all([
            Program(
                id=program_id,
                institution_id=institution_id,
                name="C02 Program One",
                code=f"C2A-{uuid4().hex[:8]}",
            ),
            Program(
                id=other_program_id,
                institution_id=institution_id,
                name="C02 Program Two",
                code=f"C2B-{uuid4().hex[:8]}",
            ),
        ])

        for name, identity_id in identities.items():
            session.add(
                UserIdentity(
                    id=identity_id,
                    issuer="https://c02-test.example",
                    subject=f"{name}-{identity_id}",
                    status="active",
                )
            )
        session.flush()

        grants = [
            AccessGrant(
                institution_id=institution_id,
                user_id=identities["config_admin"],
                role="configuration_administrator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=identities["scoped_admin"],
                program_id=program_id,
                role="configuration_administrator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=identities["operator"],
                program_id=program_id,
                role="technical_operator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=identities["access_admin"],
                role="access_administrator",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=identities["source"],
                role="counselor",
                status="active",
                revision=1,
            ),
            AccessGrant(
                institution_id=institution_id,
                user_id=identities["candidate"],
                role="counselor",
                status="active",
                revision=1,
            ),
        ]
        session.add_all(grants)
        session.flush()

        session.add_all([
            Connector(
                id=uuid4(),
                institution_id=institution_id,
                program_id=program_id,
                connector_key=f"c02-connector-one-{uuid4().hex[:6]}",
                name="C02 Program One Connector",
                status="active",
                revision=1,
            ),
            Connector(
                id=uuid4(),
                institution_id=institution_id,
                program_id=other_program_id,
                connector_key=f"c02-connector-two-{uuid4().hex[:6]}",
                name="C02 Program Two Connector",
                status="active",
                revision=1,
            ),
        ])

    context = {
        "factory": factory,
        "institution": institution_id,
        "other_institution": other_institution_id,
        "program": program_id,
        "other_program": other_program_id,
        "identities": identities,
    }

    yield context

    with factory.begin() as session:
        session.execute(
            delete(IdentityReconciliationProposal).where(
                IdentityReconciliationProposal.institution_id == institution_id
            )
        )
        # Remove P2 records referencing refresh runs/connectors first.
        session.execute(
            delete(SupportPolicyRun).where(
                SupportPolicyRun.institution_id == institution_id
            )
        )
        session.execute(
            delete(ConnectorQuarantineRecord).where(
                ConnectorQuarantineRecord.institution_id == institution_id
            )
        )
        session.execute(
            delete(ConnectorCheckpoint).where(
                ConnectorCheckpoint.institution_id == institution_id
            )
        )
        session.execute(
            delete(ConnectorFeedHealth).where(
                ConnectorFeedHealth.institution_id == institution_id
            )
        )
        session.execute(
            delete(ConnectorRefreshRun).where(
                ConnectorRefreshRun.institution_id == institution_id
            )
        )
        session.execute(
            delete(WorkloadQuotaUsage).where(
                WorkloadQuotaUsage.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            )
        )
        session.execute(
            delete(WorkloadQuotaPolicy).where(
                WorkloadQuotaPolicy.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            )
        )
        session.execute(
            delete(AccessGrantEvent).where(
                AccessGrantEvent.institution_id == institution_id
            )
        )
        session.execute(
            delete(AccessGrant).where(
                AccessGrant.institution_id == institution_id
            )
        )
        session.execute(
            delete(Connector).where(
                Connector.institution_id == institution_id
            )
        )
        # Delete configurations created by fixture identities first,
        # including any that reference identities across institution scope.
        fixture_configuration_ids = select(Configuration.id).where(
            Configuration.created_by.in_(list(identities.values()))
        )
        session.execute(
            delete(ConfigurationEvent).where(
                ConfigurationEvent.configuration_id.in_(fixture_configuration_ids)
            )
        )
        session.execute(
            delete(ConfigurationRevision).where(
                ConfigurationRevision.configuration_id.in_(fixture_configuration_ids)
            )
        )
        session.execute(
            delete(Configuration).where(
                Configuration.id.in_(fixture_configuration_ids)
            )
        )

        # Then remove remaining configuration records for this institution.
        session.execute(
            delete(ConfigurationEvent).where(
                ConfigurationEvent.institution_id == institution_id
            )
        )
        session.execute(
            delete(ConfigurationRevision).where(
                ConfigurationRevision.institution_id == institution_id
            )
        )
        session.execute(
            delete(Configuration).where(
                Configuration.institution_id == institution_id
            )
        )
        session.execute(
            delete(UserIdentity).where(
                UserIdentity.id.in_(list(identities.values()))
            )
        )
        session.execute(
            delete(Program).where(
                Program.institution_id == institution_id
            )
        )
        session.execute(
            delete(Institution).where(
                Institution.id.in_([institution_id, other_institution_id])
            )
        )


def _access(session, context, identity_name):
    return resolve_effective_access(
        session,
        user_id=context["identities"][identity_name],
        institution_id=context["institution"],
    )


def _create_quota(context, max_units=2):
    with context["factory"].begin() as session:
        return create_quota_policy(
            session,
            access=_access(session, context, "config_admin"),
            institution_id=context["institution"],
            workload_key="student_support_explanation",
            max_units=max_units,
            window_seconds=3600,
        ).id


def test_quota_policy_can_be_created_and_revised(c02_context):
    context = c02_context

    with context["factory"].begin() as session:
        access = _access(session, context, "config_admin")
        first = create_quota_policy(
            session,
            access=access,
            institution_id=context["institution"],
            workload_key="Student_Support_Explanation",
            max_units=3,
            window_seconds=3600,
        )
        assert first.workload_key == "student_support_explanation"
        assert first.revision == 1

        updated = create_quota_policy(
            session,
            access=access,
            institution_id=context["institution"],
            workload_key="student_support_explanation",
            max_units=5,
            window_seconds=1800,
        )
        assert updated.id == first.id
        assert updated.max_units == 5
        assert updated.window_seconds == 1800
        assert updated.revision == 2


def test_program_scoped_admin_cannot_create_institution_quota(c02_context):
    context = c02_context

    with context["factory"]() as session:
        with pytest.raises(PermissionError):
            create_quota_policy(
                session,
                access=_access(session, context, "scoped_admin"),
                institution_id=context["institution"],
                workload_key="student_support_explanation",
                max_units=3,
                window_seconds=3600,
            )


def test_quota_blocks_usage_after_limit(c02_context):
    context = c02_context
    _create_quota(context, max_units=2)

    with context["factory"].begin() as session:
        first = consume_workload_quota(
            session,
            institution_id=context["institution"],
            workload_key="student_support_explanation",
        )
        assert first.used_units == 1

        second = consume_workload_quota(
            session,
            institution_id=context["institution"],
            workload_key="student_support_explanation",
        )
        assert second.used_units == 2

        with pytest.raises(ValueError, match="quota exceeded"):
            consume_workload_quota(
                session,
                institution_id=context["institution"],
                workload_key="student_support_explanation",
            )


def test_quota_is_isolated_by_institution(c02_context):
    context = c02_context
    _create_quota(context, max_units=2)

    with context["factory"].begin() as session:
        session.add(
            WorkloadQuotaPolicy(
                institution_id=context["other_institution"],
                workload_key="student_support_explanation",
                max_units=1,
                window_seconds=3600,
                enabled=True,
                revision=1,
            )
        )

    with context["factory"].begin() as session:
        consume_workload_quota(
            session,
            institution_id=context["institution"],
            workload_key="student_support_explanation",
        )

    with context["factory"].begin() as session:
        usage = consume_workload_quota(
            session,
            institution_id=context["other_institution"],
            workload_key="student_support_explanation",
        )
        assert usage.used_units == 1

    with context["factory"]() as session:
        first_usage = session.execute(
            select(WorkloadQuotaUsage).where(
                WorkloadQuotaUsage.institution_id == context["institution"]
            )
        ).scalar_one()
        assert first_usage.used_units == 1


def test_missing_or_disabled_quota_fails_closed(c02_context):
    context = c02_context

    with context["factory"]() as session:
        with pytest.raises(PermissionError, match="not enabled"):
            consume_workload_quota(
                session,
                institution_id=context["institution"],
                workload_key="student_support_explanation",
            )

    _create_quota(context)

    with context["factory"].begin() as session:
        policy = session.execute(
            select(WorkloadQuotaPolicy).where(
                WorkloadQuotaPolicy.institution_id == context["institution"]
            )
        ).scalar_one()
        policy.enabled = False

    with context["factory"]() as session:
        with pytest.raises(PermissionError, match="not enabled"):
            consume_workload_quota(
                session,
                institution_id=context["institution"],
                workload_key="student_support_explanation",
            )


def test_connector_refresh_respects_program_scope(c02_context):
    context = c02_context

    with context["factory"]() as session:
        connectors = session.execute(
            select(Connector).where(
                Connector.institution_id == context["institution"]
            )
        ).scalars().all()
        connector_one = next(
            item for item in connectors
            if item.program_id == context["program"]
        )
        connector_two = next(
            item for item in connectors
            if item.program_id == context["other_program"]
        )

        access = _access(session, context, "operator")

        run = queue_connector_refresh(
            session,
            access=access,
            actor_id=context["identities"]["operator"],
            institution_id=context["institution"],
            connector_id=connector_one.id,
        )
        assert run.status == "queued"

        with pytest.raises(PermissionError):
            queue_connector_refresh(
                session,
                access=access,
                actor_id=context["identities"]["operator"],
                institution_id=context["institution"],
                connector_id=connector_two.id,
            )

        session.rollback()


def test_identity_proposal_rejects_sensitive_evidence(c02_context):
    context = c02_context

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="unsupported field"):
            create_identity_reconciliation_proposal(
                session,
                access=_access(session, context, "access_admin"),
                actor_id=context["identities"]["access_admin"],
                institution_id=context["institution"],
                source_identity_id=context["identities"]["source"],
                candidate_identity_id=context["identities"]["candidate"],
                reason_code="possible_duplicate",
                evidence={"access_token": "must-not-be-stored"},
            )


def test_identity_approval_records_decision_without_changing_access(c02_context):
    context = c02_context

    with context["factory"].begin() as session:
        proposal = create_identity_reconciliation_proposal(
            session,
            access=_access(session, context, "access_admin"),
            actor_id=context["identities"]["access_admin"],
            institution_id=context["institution"],
            source_identity_id=context["identities"]["source"],
            candidate_identity_id=context["identities"]["candidate"],
            reason_code="possible_duplicate",
            evidence={
                "source_system": "student_registry",
                "match_method": "review_queue",
                "confidence_band": "medium",
            },
        )
        proposal_id = proposal.id

    with context["factory"].begin() as session:
        grants_before = session.execute(
            select(AccessGrant).where(
                AccessGrant.institution_id == context["institution"]
            )
        ).scalars().all()
        grant_snapshot = {
            (grant.id, grant.user_id, grant.role, grant.status, grant.revision)
            for grant in grants_before
        }

        proposal = decide_identity_reconciliation(
            session,
            access=_access(session, context, "access_admin"),
            actor_id=context["identities"]["access_admin"],
            institution_id=context["institution"],
            proposal_id=proposal_id,
            decision="approved",
            decision_reason="Reviewed and recorded for follow-up.",
        )

        assert proposal.status == "approved"
        assert proposal.decided_by == context["identities"]["access_admin"]
        assert proposal.decided_at is not None

        grants_after = session.execute(
            select(AccessGrant).where(
                AccessGrant.institution_id == context["institution"]
            )
        ).scalars().all()
        assert {
            (grant.id, grant.user_id, grant.role, grant.status, grant.revision)
            for grant in grants_after
        } == grant_snapshot

        identities = session.execute(
            select(UserIdentity).where(
                UserIdentity.id.in_([
                    context["identities"]["source"],
                    context["identities"]["candidate"],
                ])
            )
        ).scalars().all()
        assert all(identity.status == "active" for identity in identities)


def test_identity_proposal_cannot_use_same_identity_twice(c02_context):
    context = c02_context

    with context["factory"]() as session:
        with pytest.raises(ValueError, match="must be different"):
            create_identity_reconciliation_proposal(
                session,
                access=_access(session, context, "access_admin"),
                actor_id=context["identities"]["access_admin"],
                institution_id=context["institution"],
                source_identity_id=context["identities"]["source"],
                candidate_identity_id=context["identities"]["source"],
                reason_code="possible_duplicate",
                evidence={},
            )


def test_connector_refresh_rejects_revoked_grant_with_stale_access(c02_context):
    context = c02_context

    with context["factory"].begin() as session:
        connectors = session.execute(
            select(Connector).where(
                Connector.institution_id == context["institution"],
                Connector.program_id == context["program"],
                Connector.status == "active",
            )
        ).scalars().all()
        assert connectors

        connector = connectors[0]
        stale_access = _access(session, context, "operator")

        operator_grants = session.execute(
            select(AccessGrant).where(
                AccessGrant.institution_id == context["institution"],
                AccessGrant.user_id == context["identities"]["operator"],
                AccessGrant.role == "technical_operator",
                AccessGrant.status == "active",
            )
        ).scalars().all()
        assert operator_grants

        from datetime import datetime, timezone

        for grant in operator_grants:
            grant.status = "revoked"
            grant.revoked_at = datetime.now(timezone.utc)
            grant.revision += 1

        session.flush()

        with pytest.raises(PermissionError):
            queue_connector_refresh(
                session,
                access=stale_access,
                actor_id=context["identities"]["operator"],
                institution_id=context["institution"],
                connector_id=connector.id,
            )

        queued = session.execute(
            select(ConnectorRefreshRun).where(
                ConnectorRefreshRun.institution_id == context["institution"],
                ConnectorRefreshRun.connector_id == connector.id,
            )
        ).scalars().all()
        assert queued == []



def test_queued_connector_refresh_is_cancelled_after_grant_revocation(
    c02_context,
):
    context = c02_context
    operator_id = context["identities"]["operator"]
    access_admin_id = context["identities"]["access_admin"]

    with context["factory"].begin() as session:
        connector = session.execute(
            select(Connector).where(
                Connector.institution_id == context["institution"],
                Connector.program_id == context["program"],
                Connector.status == "active",
            )
        ).scalars().first()
        assert connector is not None

        run = queue_connector_refresh(
            session,
            access=_access(session, context, "operator"),
            actor_id=operator_id,
            institution_id=context["institution"],
            connector_id=connector.id,
        )
        run_id = run.id

    # Read the grant in a separate session, then revoke it through the
    # production access-control service as the institution access admin.
    with context["factory"]() as session:
        grant = session.execute(
            select(AccessGrant).where(
                AccessGrant.institution_id == context["institution"],
                AccessGrant.user_id == operator_id,
                AccessGrant.role == "technical_operator",
                AccessGrant.status == "active",
            )
        ).scalars().one()
        grant_id = grant.id
        expected_revision = grant.revision

    revocation_correlation_id = uuid4()
    revocation_reason = "Operator access withdrawn during queued refresh"

    with context["factory"]() as session:
        revoke_access_grant(
            session,
            actor_id=access_admin_id,
            institution_id=context["institution"],
            grant_id=grant_id,
            expected_revision=expected_revision,
            reason=revocation_reason,
            correlation_id=revocation_correlation_id,
        )

    with context["factory"]() as session:
        revoked_grant = session.get(AccessGrant, grant_id)
        assert revoked_grant.status == "revoked"
        assert revoked_grant.revision == expected_revision + 1

        audit_event = session.execute(
            select(AccessGrantEvent).where(
                AccessGrantEvent.grant_id == grant_id,
                AccessGrantEvent.action == "revoked",
            )
        ).scalar_one()
        assert audit_event.actor_id == access_admin_id
        assert audit_event.old_role == "technical_operator"
        assert audit_event.new_role is None
        assert audit_event.reason == revocation_reason
        assert audit_event.correlation_id == revocation_correlation_id

    # A revoked operator must not be able to delegate a new grant.
    with context["factory"]() as session:
        with pytest.raises(AccessDenied):
            create_access_grant(
                session,
                actor_id=operator_id,
                institution_id=context["institution"],
                user_id=context["identities"]["candidate"],
                role="counselor",
                program_id=context["program"],
                reason="Attempted delegation after revocation",
                correlation_id=uuid4(),
            )

    # The queued worker must re-check authorization and cancel the run.
    with context["factory"].begin() as session:
        run = claim_connector_refresh(session, run_id=run_id)
        assert run.status == "cancelled"
        assert run.failure_code == "authorization_revoked"
        assert run.started_at is None
        assert run.completed_at is not None


def test_queued_connector_refresh_can_be_claimed_with_current_access(c02_context):
    context = c02_context
    actor_id = context["identities"]["operator"]

    with context["factory"].begin() as session:
        connector = session.execute(
            select(Connector).where(
                Connector.institution_id == context["institution"],
                Connector.program_id == context["program"],
                Connector.status == "active",
            )
        ).scalars().first()
        run = queue_connector_refresh(
            session,
            access=_access(session, context, "operator"),
            actor_id=actor_id,
            institution_id=context["institution"],
            connector_id=connector.id,
        )
        run_id = run.id

    with context["factory"].begin() as session:
        run = claim_connector_refresh(session, run_id=run_id)
        assert run.status == "running"
        assert run.started_at is not None
        assert run.failure_code is None

    with context["factory"].begin() as session:
        run = claim_connector_refresh(session, run_id=run_id)
        assert run.status == "running"


def test_connector_worker_fails_closed_without_published_configuration(c02_context):
    from backend.app.workers.connector_refresh_worker import run_connector_refresh

    context = c02_context
    actor_id = context["identities"]["operator"]

    with context["factory"].begin() as session:
        connector = session.execute(
            select(Connector).where(
                Connector.institution_id == context["institution"],
                Connector.program_id == context["program"],
                Connector.status == "active",
            )
        ).scalars().first()

        previous_success = datetime.now(timezone.utc)
        session.add(
            ConnectorCheckpoint(
                institution_id=context["institution"],
                connector_id=connector.id,
                source_watermark="known-good-watermark",
            )
        )
        session.add(
            ConnectorFeedHealth(
                institution_id=context["institution"],
                connector_id=connector.id,
                status="fresh",
                freshness_limit_seconds=86400,
                last_attempt_at=previous_success,
                last_success_at=previous_success,
            )
        )

        run = queue_connector_refresh(
            session,
            access=_access(session, context, "operator"),
            actor_id=actor_id,
            institution_id=context["institution"],
            connector_id=connector.id,
        )
        run_id = run.id

    result = run_connector_refresh(run_id)

    assert result["status"] == "failed"
    assert result["failure_code"] == "published_configuration_unavailable"

    with context["factory"]() as session:
        saved_run = session.get(ConnectorRefreshRun, run_id)
        assert saved_run.status == "failed"
        assert saved_run.completed_at is not None
        assert saved_run.records_seen == 0

        checkpoint = session.execute(
            select(ConnectorCheckpoint).where(
                ConnectorCheckpoint.institution_id == context["institution"],
                ConnectorCheckpoint.connector_id == saved_run.connector_id,
            )
        ).scalar_one()
        assert checkpoint.source_watermark == "known-good-watermark"

        health = session.execute(
            select(ConnectorFeedHealth).where(
                ConnectorFeedHealth.institution_id == context["institution"],
                ConnectorFeedHealth.connector_id == saved_run.connector_id,
            )
        ).scalar_one()
        assert health.status == "stale"
        assert health.last_success_at is not None
        assert abs(
            (
                health.last_success_at.replace(tzinfo=timezone.utc)
                - previous_success
            ).total_seconds()
        ) < 1
        assert health.last_failure_code == "published_configuration_unavailable"


def test_connector_worker_successfully_ingests_event(c02_context, monkeypatch):
    from copy import deepcopy
    from backend.app.models.cases import CaseEvent, SupportCase
    from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
    from backend.app.models.findings import (
        Finding,
        FindingRevision,
        FindingMembership,
    )
    from backend.app.models.signals import Signal
    from backend.app.services.finding_generation_service import (
        FindingGenerationEvidenceError,
        FindingGenerationNotFound,
        generate_findings_from_policy_run,
    )
    from sqlalchemy import text
    from backend.app.models.configuration import (
        ConfigurationEvent,
        ConfigurationRevision,
    )
    from backend.app.services.configuration_service import (
        create_configuration,
        test_configuration,
        publish_configuration,
    )
    from backend.app.services.policy_service import DEFAULT_POLICY
    from backend.app.services.c02_control_service import create_quota_policy
    from backend.app.workers.connector_refresh_worker import run_connector_refresh
    from backend.app.workers.findings_recovery_worker import recover_findings

    context = c02_context
    factory = context["factory"]
    institution_id = context["institution"]
    program_id = context["program"]
    admin_id = context["identities"]["config_admin"]
    operator_id = context["identities"]["operator"]

    learner_id = uuid4()
    cohort_id = uuid4()
    enrollment_id = uuid4()
    configuration_id = None
    policy_configuration_id = None
    connector_id = None
    run_id = None
    replay_run_id = None
    material_replay_run_id = None

    try:
        with factory.begin() as session:
            connector = session.execute(
                select(Connector).where(
                    Connector.institution_id == institution_id,
                    Connector.program_id == program_id,
                    Connector.status == "active",
                )
            ).scalars().first()
            connector_id = connector.id
            connector_key = connector.connector_key

            session.add(
                ConnectorCheckpoint(
                    institution_id=institution_id,
                    connector_id=connector_id,
                    source_watermark="previous-watermark",
                )
            )
            session.add(
                Learner(
                    id=learner_id,
                    institution_id=institution_id,
                    status="active",
                )
            )
            session.add(
                Cohort(
                    id=cohort_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    name="Worker Integration Cohort",
                    academic_year="2026",
                    code=f"WKR-{uuid4().hex[:8]}",
                    lifecycle="active",
                    timezone="UTC",
                    status="active",
                )
            )
            session.flush()
            session.add(
                Enrollment(
                    id=enrollment_id,
                    institution_id=institution_id,
                    learner_id=learner_id,
                    program_id=program_id,
                    cohort_id=cohort_id,
                    status="active",
                    start_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    revision=1,
                )
            )
            session.add(
                LearnerSourceAlias(
                    institution_id=institution_id,
                    learner_id=learner_id,
                    connector_key=connector_key,
                    external_entity_key="external-student-001",
                )
            )

        monkeypatch.setattr(
            "backend.app.services.configuration_service.execute_registered_adapter",
            lambda **kwargs: ([], "test-watermark"),
        )

        with factory.begin() as session:
            config, revision = create_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                institution_id=institution_id,
                program_id=program_id,
                kind="connector",
                content={
                    "adapter": "json_feed",
                    "connector_key": connector_key,
                    "field_mappings": {
                        "external_student_id": "student_ref",
                        "attendance_rate": "attendance_pct",
                        "missed_submissions": "missed_count",
                    },
                },
            )
            configuration_id = config.id
            revision_number = revision.revision

        with factory.begin() as session:
            tested = test_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                configuration_id=configuration_id,
                expected_revision=revision_number,
            )
            assert tested.test_result["passed"] is True

        with factory.begin() as session:
            publish_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                configuration_id=configuration_id,
                expected_revision=revision_number,
            )

        # Publish a versioned support policy for the worker to evaluate.
        with factory.begin() as session:
            policy_config, policy_revision = create_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                institution_id=institution_id,
                program_id=program_id,
                kind="policy",
                content=deepcopy(DEFAULT_POLICY),
            )
            policy_configuration_id = policy_config.id
            policy_revision_number = policy_revision.revision

        with factory.begin() as session:
            policy_test = test_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                configuration_id=policy_configuration_id,
                expected_revision=policy_revision_number,
            )
            assert policy_test.test_result["passed"] is True

        with factory.begin() as session:
            publish_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                configuration_id=policy_configuration_id,
                expected_revision=policy_revision_number,
            )

        with factory.begin() as session:
            create_quota_policy(
                session,
                access=_access(session, context, "config_admin"),
                institution_id=institution_id,
                workload_key="connector_refresh",
                max_units=3,
                window_seconds=3600,
            )

        with factory.begin() as session:
            queued = queue_connector_refresh(
                session,
                access=_access(session, context, "operator"),
                actor_id=operator_id,
                institution_id=institution_id,
                connector_id=connector_id,
            )
            run_id = queued.id

        def fake_worker_adapter(**kwargs):
            assert kwargs.get("cursor") == "previous-watermark"
            return [
                {
                    "enrollment_id": str(enrollment_id),
                    "occurred_at": "2026-01-02T12:00:00+00:00",
                    "external_event_id": "worker-success-event",
                    "revision": 1,
                    "kind": "attendance",
                    "attendance_pct": 60.0,
                    "missed_count": 3,
                    "provenance": {"source": "integration-test"},
                },
                {
                    "student_ref": "external-student-001",
                    "occurred_at": "2026-01-03T12:00:00+00:00",
                    "external_event_id": "worker-external-id-event",
                    "revision": 1,
                    "kind": "attendance",
                    "attendance_pct": 87.5,
                    "provenance": {"source": "integration-test"},
                },
                {
                    "student_ref": "unknown-student-999",
                    "occurred_at": "2026-01-04T12:00:00+00:00",
                    "external_event_id": "worker-unknown-id-event",
                    "revision": 1,
                    "kind": "attendance",
                    "attendance_pct": 87.5,
                    "provenance": {"source": "integration-test"},
                },
                {
                    "enrollment_id": "not-a-valid-uuid",
                    "occurred_at": "2026-01-02T12:00:00+00:00",
                    "external_event_id": "private-event-identifier",
                    "revision": 1,
                    "kind": "attendance",
                    "attendance_pct": 87.5,
                    "provenance": {"source": "integration-test"},
                },
            ], "worker-watermark"

        monkeypatch.setattr(
            "backend.app.workers.connector_refresh_worker.execute_registered_adapter",
            fake_worker_adapter,
        )

        result = run_connector_refresh(run_id)

        assert result["status"] == "succeeded", f"Worker result: {result!r}"
        assert result["records_seen"] == 4
        assert result["records_created"] == 2
        assert result["records_updated"] == 0
        assert result["records_quarantined"] == 2

        with factory() as session:
            saved_run = session.get(ConnectorRefreshRun, run_id)
            assert saved_run.status == "succeeded"
            assert saved_run.source_watermark == "worker-watermark"
            assert saved_run.records_seen == 4
            assert saved_run.records_created == 2
            assert saved_run.completed_at is not None

            policy_run = session.execute(
                select(SupportPolicyRun).where(
                    SupportPolicyRun.refresh_run_id == run_id
                )
            ).scalar_one()

            assert policy_run.status == "completed"
            assert policy_run.configuration_id == policy_configuration_id
            assert policy_run.configuration_revision == policy_revision_number
            assert policy_run.evaluated_count == 1
            assert policy_run.affected_count == 1
            assert policy_run.findings_generation_status == "completed"
            assert policy_run.findings_generation_failure_code is None

            # Simulate a failed generation and verify bounded recovery.
            policy_run.findings_generation_status = "failed"
            policy_run.findings_generation_failure_code = (
                "findings_generation_failed"
            )
            session.commit()

            recovery_result = recover_findings(limit=10)
            assert recovery_result["selected"] >= 1
            assert recovery_result["completed"] == recovery_result["selected"]
            assert recovery_result["failed"] == 0
            assert recovery_result["skipped"] == 0

            session.refresh(policy_run)
            assert policy_run.findings_generation_status == "completed"
            assert policy_run.findings_generation_failure_code is None

            automatic_findings = session.execute(
                select(Finding).where(
                    Finding.institution_id == institution_id,
                    Finding.program_id == program_id,
                )
            ).scalars().all()
            assert len(automatic_findings) == 1

            # P3 security: reject the valid run when supplied with another program scope.
            with pytest.raises(FindingGenerationNotFound):
                generate_findings_from_policy_run(
                    session,
                    institution_id=institution_id,
                    program_id=context["other_program"],
                    policy_run_id=policy_run.id,
                )

            # P3: generate a cohort finding from the correctly scoped P2 run.
            first_generation = generate_findings_from_policy_run(
                session,
                institution_id=institution_id,
                program_id=program_id,
                policy_run_id=policy_run.id,
            )
            assert first_generation["policy_run_id"] == str(policy_run.id)
            assert first_generation["evaluated_event_count"] == 1
            assert first_generation["affected_event_count"] == 1
            assert first_generation["created_count"] == 0
            assert len(first_generation["findings"]) == 1
            cohort_triggers = session.execute(
                select(P3TriggerOutbox).where(
                    P3TriggerOutbox.institution_id == institution_id,
                    P3TriggerOutbox.program_id == program_id,
                    P3TriggerOutbox.capability == "cohort_investigation",
                )
            ).scalars().all()
            assert len(cohort_triggers) == 1
            assert cohort_triggers[0].status == "deferred"
            assert cohort_triggers[0].defer_reason == "provider_approval_required"
            assert cohort_triggers[0].trigger_revision > 0

            # P3: reject a fabricated source revision reference.
            original_summary = deepcopy(policy_run.result_summary)
            tampered_summary = deepcopy(original_summary)
            tampered_summary["source_event_revision_ids"][0] = str(uuid4())
            policy_run.result_summary = tampered_summary

            with pytest.raises(FindingGenerationEvidenceError):
                generate_findings_from_policy_run(
                    session,
                    institution_id=institution_id,
                    program_id=program_id,
                    policy_run_id=policy_run.id,
                )

            # Restore the valid evidence before the idempotency replay.
            policy_run.result_summary = original_summary

            saved_findings = session.execute(
                select(Finding).where(
                    Finding.institution_id == institution_id,
                    Finding.program_id == program_id,
                )
            ).scalars().all()
            assert len(saved_findings) == 1

            saved_memberships = session.execute(
                select(FindingMembership).where(
                    FindingMembership.institution_id == institution_id,
                    FindingMembership.program_id == program_id,
                    FindingMembership.finding_id == saved_findings[0].id,
                )
            ).scalars().all()
            assert len(saved_memberships) == 1
            assert saved_memberships[0].enrollment_id == enrollment_id

            # Replaying P3 generation must not create duplicate records.
            retry_generation = generate_findings_from_policy_run(
                session,
                institution_id=institution_id,
                program_id=program_id,
                policy_run_id=policy_run.id,
            )
            assert retry_generation["created_count"] == 0
            assert len(retry_generation["findings"]) == 1
            cohort_triggers_after_retry = session.execute(
                select(P3TriggerOutbox).where(
                    P3TriggerOutbox.institution_id == institution_id,
                    P3TriggerOutbox.program_id == program_id,
                    P3TriggerOutbox.capability == "cohort_investigation",
                )
            ).scalars().all()
            assert len(cohort_triggers_after_retry) == 1
            assert cohort_triggers_after_retry[0].id == cohort_triggers[0].id

            findings_after_retry = session.execute(
                select(Finding).where(
                    Finding.institution_id == institution_id,
                    Finding.program_id == program_id,
                )
            ).scalars().all()
            assert len(findings_after_retry) == 1

            memberships_after_retry = session.execute(
                select(FindingMembership).where(
                    FindingMembership.institution_id == institution_id,
                    FindingMembership.program_id == program_id,
                    FindingMembership.finding_id == saved_findings[0].id,
                )
            ).scalars().all()
            assert len(memberships_after_retry) == 1

            summary = policy_run.result_summary
            assert summary["metric"] == "priority_outreach_eligibility"
            assert summary["unit"] == "source_event_records"
            assert summary["threshold"]["value"] == 75
            assert summary["missed_submissions_threshold"] == 2
            assert summary["records_with_attendance"] == 2
            assert summary["records_missing_attendance"] == 0
            assert summary["records_with_missed_submissions"] == 1
            assert summary["records_missing_missed_submissions"] == 1
            assert summary["decision_missing_data_count"] == 1
            assert summary["mean_attendance_rate"] == 73.75
            assert summary["cases_created"] == 1
            assert len(summary["source_event_revision_ids"]) == 2

            cohort_summary = summary["cohorts"][str(cohort_id)]
            assert cohort_summary["event_records"] == 2
            assert cohort_summary["evaluated_count"] == 1
            assert cohort_summary["affected_count"] == 1
            assert cohort_summary["records_with_missed_submissions"] == 1
            assert cohort_summary["records_missing_missed_submissions"] == 1
            assert cohort_summary["decision_missing_data_count"] == 1
            assert cohort_summary["mean_attendance_rate"] == 73.75

            active_cases = session.execute(
                select(SupportCase).where(
                    SupportCase.enrollment_id == enrollment_id,
                    SupportCase.status != "resolved",
                )
            ).scalars().all()
            assert len(active_cases) == 1

            case_events = session.execute(
                select(CaseEvent).where(
                    CaseEvent.case_id == active_cases[0].id
                )
            ).scalars().all()
            assert len(case_events) == 1
            assert case_events[0].event_type == "case_created"

            quarantine = session.execute(
                select(ConnectorQuarantineRecord).where(
                    ConnectorQuarantineRecord.institution_id == institution_id,
                    ConnectorQuarantineRecord.connector_id == connector_id,
                    ConnectorQuarantineRecord.refresh_run_id == run_id,
                )
            ).scalars().all()

            assert len(quarantine) == 2
            assert {item.reason_code for item in quarantine} == {
                "invalid_enrollment_id",
                "identity_not_found",
            }
            invalid_quarantine = next(
                item for item in quarantine
                if item.reason_code == "invalid_enrollment_id"
            )
            assert invalid_quarantine.status == "quarantined"
            assert len(invalid_quarantine.payload_digest) == 64
            assert invalid_quarantine.external_event_id is None
            assert invalid_quarantine.safe_record == {
                "field_types": {
                    "enrollment_id": "str",
                    "occurred_at": "str",
                    "external_event_id": "str",
                    "revision": "int",
                    "kind": "str",
                    "provenance": "dict",
                    "attendance_pct": "float",
                }
            }
            assert "private-event-identifier" not in str(
                invalid_quarantine.safe_record
            )

            checkpoint = session.execute(
                select(ConnectorCheckpoint).where(
                    ConnectorCheckpoint.institution_id == institution_id,
                    ConnectorCheckpoint.connector_id == connector_id,
                )
            ).scalar_one()

            assert checkpoint.source_watermark == "worker-watermark"
            assert checkpoint.last_successful_run_id == run_id
            assert checkpoint.configuration_id == configuration_id
            assert checkpoint.configuration_revision == revision_number
            assert checkpoint.program_id == program_id

            feed_health = session.execute(
                select(ConnectorFeedHealth).where(
                    ConnectorFeedHealth.institution_id == institution_id,
                    ConnectorFeedHealth.connector_id == connector_id,
                )
            ).scalar_one()

            assert feed_health.status == "fresh"
            assert feed_health.last_success_at is not None
            assert feed_health.last_failure_code is None

            event = session.execute(
                select(LearningEvent).where(
                    LearningEvent.enrollment_id == enrollment_id,
                    LearningEvent.external_event_id == "worker-success-event",
                )
            ).scalar_one()
            event_revision = session.execute(
                select(LearningEventRevision).where(
                    LearningEventRevision.learning_event_id == event.id,
                    LearningEventRevision.revision == 1,
                )
            ).scalar_one()

            assert event_revision.kind == "attendance"
            assert event_revision.attendance_rate == 60.0
            assert event_revision.missed_submissions == 3
            assert event_revision.provenance["connector_key"] == connector_key
            assert event_revision.provenance["configuration_revision"] == 1

        # Apply a material evidence update to the existing event.
        with factory.begin() as session:
            replay_queued = queue_connector_refresh(
                session,
                access=_access(session, context, "operator"),
                actor_id=operator_id,
                institution_id=institution_id,
                connector_id=connector_id,
            )
            replay_run_id = replay_queued.id

        material_record = {
            "enrollment_id": str(enrollment_id),
            "occurred_at": "2026-01-02T12:00:00+00:00",
            "external_event_id": "worker-success-event",
            "revision": 2,
            "kind": "attendance",
            "attendance_pct": 55.0,
            "missed_count": 4,
            "provenance": {"source": "integration-test"},
        }

        monkeypatch.setattr(
            "backend.app.workers.connector_refresh_worker.execute_registered_adapter",
            lambda **kwargs: ([material_record], "material-update-watermark"),
        )

        replay_result = run_connector_refresh(replay_run_id)
        assert replay_result["status"] == "succeeded"
        assert replay_result["records_created"] == 0
        assert replay_result["records_updated"] == 1

        with factory() as session:
            case = session.execute(
                select(SupportCase).where(
                    SupportCase.enrollment_id == enrollment_id,
                    SupportCase.status != "resolved",
                )
            ).scalar_one()
            events = session.execute(
                select(CaseEvent).where(CaseEvent.case_id == case.id)
            ).scalars().all()
            assert len(events) == 2
            assert {event.event_type for event in events} == {
                "case_created",
                "evidence_updated",
            }
            outbox_rows = session.execute(
                select(P3TriggerOutbox).where(
                    P3TriggerOutbox.case_id == case.id,
                    P3TriggerOutbox.capability == "learner_case_preparation",
                )
            ).scalars().all()
            assert len(outbox_rows) == 1
            assert outbox_rows[0].status == "deferred"

        # Replay revision 2; event and outbox counts must remain unchanged.
        with factory.begin() as session:
            material_replay_queued = queue_connector_refresh(
                session,
                access=_access(session, context, "operator"),
                actor_id=operator_id,
                institution_id=institution_id,
                connector_id=connector_id,
            )
            material_replay_run_id = material_replay_queued.id

        monkeypatch.setattr(
            "backend.app.workers.connector_refresh_worker.execute_registered_adapter",
            lambda **kwargs: ([material_record], "material-replay-watermark"),
        )

        material_replay_result = run_connector_refresh(material_replay_run_id)
        assert material_replay_result["status"] == "succeeded"
        assert material_replay_result["records_created"] == 0
        assert material_replay_result["records_updated"] == 0

        with factory() as session:
            case = session.execute(
                select(SupportCase).where(
                    SupportCase.enrollment_id == enrollment_id,
                    SupportCase.status != "resolved",
                )
            ).scalar_one()
            events = session.execute(
                select(CaseEvent).where(CaseEvent.case_id == case.id)
            ).scalars().all()
            assert len(events) == 2
            outbox_rows = session.execute(
                select(P3TriggerOutbox).where(
                    P3TriggerOutbox.case_id == case.id,
                    P3TriggerOutbox.capability == "learner_case_preparation",
                )
            ).scalars().all()
            assert len(outbox_rows) == 1

        with factory() as session:
            external_event = session.execute(
                select(LearningEvent).where(
                    LearningEvent.enrollment_id == enrollment_id,
                    LearningEvent.external_event_id == "worker-external-id-event",
                )
            ).scalar_one()
            assert external_event.enrollment_id == enrollment_id

    finally:
        with factory.begin() as session:
            # P3 findings are immutable. Disable their guards only while
            # removing this test's own rows, then restore them immediately.
            session.execute(text(
                "ALTER TABLE finding_memberships "
                "DISABLE TRIGGER trg_finding_memberships_immutable"
            ))
            session.execute(text(
                "ALTER TABLE finding_revisions "
                "DISABLE TRIGGER trg_finding_revisions_immutable"
            ))

            session.execute(
                delete(FindingMembership).where(
                    FindingMembership.institution_id == institution_id
                )
            )
            session.execute(text(
                "ALTER TABLE finding_memberships "
                "ENABLE TRIGGER trg_finding_memberships_immutable"
            ))

            session.execute(
                delete(P3TriggerOutbox).where(
                    P3TriggerOutbox.institution_id == institution_id,
                    P3TriggerOutbox.capability == "cohort_investigation",
                )
            )
            session.execute(
                delete(FindingRevision).where(
                    FindingRevision.institution_id == institution_id
                )
            )
            session.execute(text(
                "ALTER TABLE finding_revisions "
                "ENABLE TRIGGER trg_finding_revisions_immutable"
            ))

            session.execute(
                delete(Finding).where(
                    Finding.institution_id == institution_id
                )
            )
            session.execute(
                delete(Signal).where(
                    Signal.institution_id == institution_id
                )
            )

            case_ids = select(SupportCase.id).where(
                SupportCase.enrollment_id == enrollment_id
            )
            session.execute(
                delete(P3TriggerOutbox).where(
                    P3TriggerOutbox.case_id.in_(case_ids)
                )
            )
            session.execute(
                delete(CaseEvent).where(CaseEvent.case_id.in_(case_ids))
            )
            session.execute(
                delete(SupportCase).where(
                    SupportCase.enrollment_id == enrollment_id
                )
            )
            session.execute(
                delete(LearningEventRevision).where(
                    LearningEventRevision.learning_event_id.in_(
                        select(LearningEvent.id).where(
                            LearningEvent.enrollment_id == enrollment_id
                        )
                    )
                )
            )
            session.execute(
                delete(LearningEvent).where(
                    LearningEvent.enrollment_id == enrollment_id
                )
            )

            if connector_id is not None:
                session.execute(
                    delete(ConnectorCheckpoint).where(
                        ConnectorCheckpoint.connector_id == connector_id
                    )
                )

            for cleanup_run_id in (run_id, replay_run_id, material_replay_run_id):
                if cleanup_run_id is None:
                    continue
                session.execute(
                    delete(SupportPolicyRun).where(
                        SupportPolicyRun.refresh_run_id == cleanup_run_id
                    )
                )
                session.execute(
                    delete(ConnectorQuarantineRecord).where(
                        ConnectorQuarantineRecord.refresh_run_id == cleanup_run_id
                    )
                )
                session.execute(
                    delete(ConnectorRefreshRun).where(
                        ConnectorRefreshRun.id == cleanup_run_id
                    )
                )

            if connector_id is not None:
                session.execute(
                    delete(ConnectorFeedHealth).where(
                        ConnectorFeedHealth.connector_id == connector_id
                    )
                )

            session.execute(
                delete(LearnerSourceAlias).where(
                    LearnerSourceAlias.institution_id == institution_id,
                    LearnerSourceAlias.learner_id == learner_id,
                )
            )
            session.execute(
                delete(Enrollment).where(Enrollment.id == enrollment_id)
            )
            session.execute(delete(Learner).where(Learner.id == learner_id))
            session.execute(delete(Cohort).where(Cohort.id == cohort_id))

            for config_id in (configuration_id, policy_configuration_id):
                if config_id is not None:
                    session.execute(
                        delete(ConfigurationEvent).where(
                            ConfigurationEvent.configuration_id == config_id
                        )
                    )
                    session.execute(
                        delete(ConfigurationRevision).where(
                            ConfigurationRevision.configuration_id == config_id
                        )
                    )
                    session.execute(
                        delete(Configuration).where(
                            Configuration.id == config_id
                        )
                    )

            session.execute(
                delete(WorkloadQuotaUsage).where(
                    WorkloadQuotaUsage.institution_id == institution_id
                )
            )
            session.execute(
                delete(WorkloadQuotaPolicy).where(
                    WorkloadQuotaPolicy.institution_id == institution_id,
                    WorkloadQuotaPolicy.workload_key == "connector_refresh",
                )
            )



def test_connector_worker_stops_on_ambiguous_identity_without_advancing_checkpoint(
    c02_context, monkeypatch
):
    from backend.app.models.configuration import (
        ConfigurationEvent,
        ConfigurationRevision,
    )
    from backend.app.services.configuration_service import (
        create_configuration,
        test_configuration,
        publish_configuration,
    )
    from backend.app.services.c02_control_service import create_quota_policy
    from backend.app.workers.connector_refresh_worker import run_connector_refresh

    context = c02_context
    factory = context["factory"]
    institution_id = context["institution"]
    program_id = context["program"]
    admin_id = context["identities"]["config_admin"]
    operator_id = context["identities"]["operator"]

    learner_id = uuid4()
    cohort_ids = [uuid4(), uuid4()]
    enrollment_ids = [uuid4(), uuid4()]
    configuration_id = None
    connector_id = None
    run_id = None
    previous_success = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)

    try:
        with factory.begin() as session:
            connector = session.execute(
                select(Connector).where(
                    Connector.institution_id == institution_id,
                    Connector.program_id == program_id,
                    Connector.status == "active",
                )
            ).scalars().first()
            assert connector is not None
            connector_id = connector.id
            connector_key = connector.connector_key

            session.add(
                ConnectorCheckpoint(
                    institution_id=institution_id,
                    connector_id=connector_id,
                    source_watermark="previous-watermark",
                )
            )
            session.add(
                ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=connector_id,
                    status="fresh",
                    freshness_limit_seconds=86400,
                    last_success_at=previous_success,
                )
            )
            session.add(
                Learner(
                    id=learner_id,
                    institution_id=institution_id,
                    status="active",
                )
            )
            for index, cohort_id in enumerate(cohort_ids):
                session.add(
                    Cohort(
                        id=cohort_id,
                        institution_id=institution_id,
                        program_id=program_id,
                        name=f"Ambiguous Identity Cohort {index + 1}",
                        academic_year="2026",
                        code=f"AMB-{uuid4().hex[:8]}",
                        lifecycle="active",
                        timezone="UTC",
                        status="active",
                    )
                )
            session.flush()

            for enrollment_id, cohort_id in zip(enrollment_ids, cohort_ids):
                session.add(
                    Enrollment(
                        id=enrollment_id,
                        institution_id=institution_id,
                        learner_id=learner_id,
                        program_id=program_id,
                        cohort_id=cohort_id,
                        status="active",
                        start_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                        revision=1,
                    )
                )

            session.add(
                LearnerSourceAlias(
                    institution_id=institution_id,
                    learner_id=learner_id,
                    connector_key=connector_key,
                    external_entity_key="ambiguous-student-001",
                )
            )

        monkeypatch.setattr(
            "backend.app.services.configuration_service.execute_registered_adapter",
            lambda **kwargs: ([], "test-watermark"),
        )

        with factory.begin() as session:
            config, revision = create_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                institution_id=institution_id,
                program_id=program_id,
                kind="connector",
                content={
                    "adapter": "json_feed",
                    "connector_key": connector_key,
                    "field_mappings": {
                        "external_student_id": "student_ref",
                        "attendance_rate": "attendance_pct",
                    },
                },
            )
            configuration_id = config.id
            revision_number = revision.revision

        with factory.begin() as session:
            tested = test_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                configuration_id=configuration_id,
                expected_revision=revision_number,
            )
            assert tested.test_result["passed"] is True

        with factory.begin() as session:
            publish_configuration(
                session,
                access=_access(session, context, "config_admin"),
                actor_id=admin_id,
                configuration_id=configuration_id,
                expected_revision=revision_number,
            )

        with factory.begin() as session:
            create_quota_policy(
                session,
                access=_access(session, context, "config_admin"),
                institution_id=institution_id,
                workload_key="connector_refresh",
                max_units=2,
                window_seconds=3600,
            )

        with factory.begin() as session:
            queued = queue_connector_refresh(
                session,
                access=_access(session, context, "operator"),
                actor_id=operator_id,
                institution_id=institution_id,
                connector_id=connector_id,
            )
            run_id = queued.id

        def fake_worker_adapter(**kwargs):
            assert kwargs.get("cursor") == "previous-watermark"
            return [
                {
                    "student_ref": "ambiguous-student-001",
                    "occurred_at": "2026-12-01T10:00:00+00:00",
                    "external_event_id": "ambiguous-worker-event",
                    "revision": 1,
                    "kind": "attendance",
                    "attendance_pct": 87.5,
                    "provenance": {"source": "ambiguous-identity-test"},
                },
            ], "must-not-be-committed-watermark"

        monkeypatch.setattr(
            "backend.app.workers.connector_refresh_worker.execute_registered_adapter",
            fake_worker_adapter,
        )

        result = run_connector_refresh(run_id)

        assert result["status"] == "failed"
        assert result["failure_code"] == "identity_ambiguous"

        with factory() as session:
            saved_run = session.get(ConnectorRefreshRun, run_id)
            assert saved_run.status == "failed"
            assert saved_run.failure_code == "identity_ambiguous"
            assert saved_run.completed_at is not None

            checkpoint = session.execute(
                select(ConnectorCheckpoint).where(
                    ConnectorCheckpoint.institution_id == institution_id,
                    ConnectorCheckpoint.connector_id == connector_id,
                )
            ).scalar_one()
            assert checkpoint.source_watermark == "previous-watermark"
            assert checkpoint.last_successful_run_id is None

            quarantine = session.execute(
                select(ConnectorQuarantineRecord).where(
                    ConnectorQuarantineRecord.institution_id == institution_id,
                    ConnectorQuarantineRecord.connector_id == connector_id,
                    ConnectorQuarantineRecord.refresh_run_id == run_id,
                )
            ).scalars().all()
            assert len(quarantine) == 1
            assert quarantine[0].reason_code == "identity_ambiguous"
            assert quarantine[0].status == "quarantined"

            health = session.execute(
                select(ConnectorFeedHealth).where(
                    ConnectorFeedHealth.institution_id == institution_id,
                    ConnectorFeedHealth.connector_id == connector_id,
                )
            ).scalar_one()
            assert health.status == "stale"
            assert health.last_success_at == previous_success
            assert health.last_failure_code == "identity_ambiguous"

            event = session.execute(
                select(LearningEvent).where(
                    LearningEvent.external_event_id == "ambiguous-worker-event",
                )
            ).scalars().all()
            assert event == []

    finally:
        with factory.begin() as session:
            if run_id is not None:
                session.execute(
                    delete(ConnectorCheckpoint).where(
                        ConnectorCheckpoint.institution_id == institution_id,
                        ConnectorCheckpoint.connector_id == connector_id,
                    )
                )
                event_ids = select(LearningEvent.id).where(
                    LearningEvent.enrollment_id.in_(enrollment_ids)
                )
                session.execute(
                    delete(LearningEventRevision).where(
                        LearningEventRevision.learning_event_id.in_(event_ids)
                    )
                )
                session.execute(
                    delete(LearningEvent).where(
                        LearningEvent.enrollment_id.in_(enrollment_ids)
                    )
                )
                session.execute(
                    delete(SupportPolicyRun).where(
                        SupportPolicyRun.refresh_run_id == run_id
                    )
                )
                session.execute(
                    delete(ConnectorQuarantineRecord).where(
                        ConnectorQuarantineRecord.refresh_run_id == run_id
                    )
                )
                session.execute(
                    delete(ConnectorCheckpoint).where(
                        ConnectorCheckpoint.last_successful_run_id == run_id
                    )
                )
                session.flush()
                session.execute(
                    delete(ConnectorRefreshRun).where(
                        ConnectorRefreshRun.id == run_id
                    )
                )

            if connector_id is not None:
                session.execute(
                    delete(ConnectorFeedHealth).where(
                        ConnectorFeedHealth.institution_id == institution_id,
                        ConnectorFeedHealth.connector_id == connector_id,
                    )
                )

            session.execute(
                delete(LearnerSourceAlias).where(
                    LearnerSourceAlias.institution_id == institution_id,
                    LearnerSourceAlias.learner_id == learner_id,
                )
            )
            session.execute(
                delete(Enrollment).where(
                    Enrollment.id.in_(enrollment_ids)
                )
            )
            session.execute(
                delete(Learner).where(Learner.id == learner_id)
            )
            session.execute(
                delete(Cohort).where(Cohort.id.in_(cohort_ids))
            )

            if configuration_id is not None:
                session.execute(
                    delete(ConfigurationEvent).where(
                        ConfigurationEvent.configuration_id == configuration_id
                    )
                )
                session.execute(
                    delete(ConfigurationRevision).where(
                        ConfigurationRevision.configuration_id == configuration_id
                    )
                )
                session.execute(
                    delete(Configuration).where(
                        Configuration.id == configuration_id
                    )
                )

            session.execute(
                delete(WorkloadQuotaUsage).where(
                    WorkloadQuotaUsage.institution_id == institution_id
                )
            )
            session.execute(
                delete(WorkloadQuotaPolicy).where(
                    WorkloadQuotaPolicy.institution_id == institution_id,
                    WorkloadQuotaPolicy.workload_key == "connector_refresh",
                )
            )

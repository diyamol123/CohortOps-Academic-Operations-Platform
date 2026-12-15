from uuid import uuid4
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Cohort, Institution, Program
from backend.app.models.learning_events import Connector
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.c02_controls import ConnectorRefreshRun
from backend.app.models.p2_monitoring import (
    ConnectorCheckpoint,
    ConnectorFeedHealth,
    SupportPolicyRun,
)
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


@pytest.fixture
def monitoring_api_context():
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    user_id = uuid4()
    issuer = "https://monitoring-api-test.example"
    subject = f"monitoring-api-{user_id}"

    with factory.begin() as session:
        session.add(
            Institution(
                id=institution_id,
                name="Monitoring API Test Institution",
                code=f"MAT-{uuid4().hex[:8]}",
            )
        )
        session.add(
            UserIdentity(
                id=user_id,
                issuer=issuer,
                subject=subject,
                status="active",
            )
        )
        session.flush()
        session.add(Program(
            id=program_id,
            institution_id=institution_id,
            name="Monitoring API Test Program",
            code=f"MATP-{uuid4().hex[:8]}",
        ))
        session.flush()
        session.add(Cohort(
            id=cohort_id,
            institution_id=institution_id,
            program_id=program_id,
            name="Monitoring API Test Cohort",
            academic_year="2026-2027",
            code=f"MATC-{uuid4().hex[:8]}",
        ))
        session.flush()
        session.add(
            AccessGrant(
                institution_id=institution_id,
                user_id=user_id,
                program_id=program_id,
                cohort_id=None,
                role="technical_operator",
                status="active",
                revision=1,
            )
        )

    principal = AuthenticatedPrincipal(
        user_id=user_id,
        issuer=issuer,
        subject=subject,
    )

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    original = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: principal

    try:
        with TestClient(app) as client:
            yield client, institution_id, program_id, cohort_id
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        with factory.begin() as session:
            session.query(Connector).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(AccessGrant).filter_by(
                institution_id=institution_id
            ).delete()
            session.query(Cohort).filter_by(id=cohort_id).delete()
            session.query(Program).filter_by(id=program_id).delete()
            session.query(Institution).filter_by(
                id=institution_id
            ).delete()
            session.query(UserIdentity).filter_by(id=user_id).delete()


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/connector-monitoring/health",
        "/api/v1/connector-monitoring/checkpoints",
        "/api/v1/connector-monitoring/quarantine",
    ],
)
def test_monitoring_read_endpoints_return_scoped_empty_lists(
    monitoring_api_context, path
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    response = client.get(path, params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            })

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "count": 0}


def test_monitoring_read_endpoints_require_authentication(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    app.dependency_overrides.pop(get_current_user, None)

    response = client.get(
        "/api/v1/connector-monitoring/health",
        params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
    )

    assert response.status_code == 401



def test_monitoring_read_endpoints_reject_non_technical_operator(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()

    with factory.begin() as session:
        grant = session.query(AccessGrant).filter_by(
            institution_id=institution_id
        ).one()
        grant.role = "counselor"

    for path in (
        "/api/v1/connector-monitoring/health",
        "/api/v1/connector-monitoring/checkpoints",
        "/api/v1/connector-monitoring/quarantine",
    ):
        response = client.get(
            path, params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            }
        )
        assert response.status_code == 404, response.text


def test_monitoring_endpoints_isolate_institutions_and_hide_watermark(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()
    other_institution_id = uuid4()
    own_connector_id = uuid4()
    other_connector_id = uuid4()
    secret_watermark = "PRIVATE-SOURCE-WATERMARK-DO-NOT-EXPOSE"

    try:
        with factory.begin() as session:
            session.add(
                Institution(
                    id=other_institution_id,
                    name="Other Monitoring Institution",
                    code=f"OMI-{uuid4().hex[:8]}",
                )
            )
            session.flush()

            session.add_all([
                Connector(
                    id=own_connector_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    connector_key=f"own-{uuid4().hex[:8]}",
                    name="Own test connector",
                    status="active",
                    revision=1,
                ),
                Connector(
                    id=other_connector_id,
                    institution_id=other_institution_id,
                    connector_key=f"other-{uuid4().hex[:8]}",
                    name="Other test connector",
                    status="active",
                    revision=1,
                ),
            ])
            session.flush()

            session.add_all([
                ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=own_connector_id,
                    status="fresh",
                    freshness_limit_seconds=3600,
                ),
                ConnectorFeedHealth(
                    institution_id=other_institution_id,
                    connector_id=other_connector_id,
                    status="failed",
                    freshness_limit_seconds=3600,
                ),
                ConnectorCheckpoint(
                    institution_id=institution_id,
                    connector_id=own_connector_id,
                    source_watermark=secret_watermark,
                ),
                ConnectorCheckpoint(
                    institution_id=other_institution_id,
                    connector_id=other_connector_id,
                    source_watermark="OTHER-INSTITUTION-SECRET",
                ),
            ])

        health = client.get(
            "/api/v1/connector-monitoring/health",
            params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
        )
        assert health.status_code == 200, health.text
        health_items = health.json()["items"]
        assert [item["connector_id"] for item in health_items] == [
            str(own_connector_id)
        ]

        checkpoints = client.get(
            "/api/v1/connector-monitoring/checkpoints",
            params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
        )
        assert checkpoints.status_code == 200, checkpoints.text
        checkpoint_items = checkpoints.json()["items"]
        assert [item["connector_id"] for item in checkpoint_items] == [
            str(own_connector_id)
        ]
        assert checkpoint_items[0]["has_source_watermark"] is True

        response_text = health.text + checkpoints.text
        assert secret_watermark not in response_text
        assert "OTHER-INSTITUTION-SECRET" not in response_text
        assert str(other_connector_id) not in response_text

    finally:
        with factory.begin() as session:
            session.query(ConnectorCheckpoint).filter(
                ConnectorCheckpoint.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(ConnectorFeedHealth).filter(
                ConnectorFeedHealth.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(Connector).filter(
                Connector.id.in_([own_connector_id, other_connector_id])
            ).delete(synchronize_session=False)
            session.query(Institution).filter_by(
                id=other_institution_id
            ).delete(synchronize_session=False)

def test_monitoring_health_calculates_effective_freshness(monitoring_api_context):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()
    connector_ids = [uuid4() for _ in range(4)]
    now = datetime.now(timezone.utc)

    try:
        with factory.begin() as session:
            session.add_all([
                Connector(
                    id=connector_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    connector_key=f"freshness-{index}-{uuid4().hex[:8]}",
                    name=f"Freshness test connector {index}",
                    status="active",
                    revision=1,
                )
                for index, connector_id in enumerate(connector_ids)
            ])
            session.flush()

            session.add_all([
                ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=connector_ids[0],
                    status="fresh",
                    freshness_limit_seconds=3600,
                    last_success_at=now - timedelta(hours=2),
                ),
                ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=connector_ids[1],
                    status="fresh",
                    freshness_limit_seconds=3600,
                    last_success_at=now - timedelta(minutes=5),
                ),
                ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=connector_ids[2],
                    status="failed",
                    freshness_limit_seconds=3600,
                    last_success_at=now - timedelta(hours=2),
                    last_failure_code="connector_execution_failed",
                ),
                ConnectorFeedHealth(
                    institution_id=institution_id,
                    connector_id=connector_ids[3],
                    status="never_synced",
                    freshness_limit_seconds=3600,
                ),
            ])

        response = client.get(
            "/api/v1/connector-monitoring/health",
            params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
        )
        assert response.status_code == 200, response.text

        statuses = {
            item["connector_id"]: item["status"]
            for item in response.json()["items"]
        }
        assert statuses[str(connector_ids[0])] == "stale"
        assert statuses[str(connector_ids[1])] == "fresh"
        assert statuses[str(connector_ids[2])] == "failed"
        assert statuses[str(connector_ids[3])] == "never_synced"

    finally:
        with factory.begin() as session:
            session.query(ConnectorFeedHealth).filter(
                ConnectorFeedHealth.connector_id.in_(connector_ids)
            ).delete(synchronize_session=False)
            session.query(Connector).filter(
                Connector.id.in_(connector_ids)
            ).delete(synchronize_session=False)


def test_policy_runs_endpoint_returns_scoped_results(monitoring_api_context):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()
    other_institution_id = uuid4()
    run_id = uuid4()
    refresh_run_id = uuid4()
    config_id = uuid4()
    other_program_id = uuid4()
    other_config_id = uuid4()
    other_refresh_run_id = uuid4()
    connector_id = uuid4()
    other_connector_id = uuid4()

    try:
        with factory.begin() as session:
            session.add(Institution(
                id=other_institution_id,
                name="Other Monitoring Institution",
                code=f"OTHER-{uuid4().hex[:8]}",
            ))
            user_id = session.query(AccessGrant.user_id).filter_by(
                institution_id=institution_id
            ).scalar()

            session.add_all([
                Program(
                    id=other_program_id, institution_id=other_institution_id,
                    name="Other Monitoring Program", code=f"OTHER-{uuid4().hex[:8]}",
                ),
                Connector(
                    id=connector_id, institution_id=institution_id,
                    program_id=program_id, connector_key=f"monitor-{uuid4().hex[:8]}",
                    name="Monitoring Test Connector", status="active", revision=1,
                ),
                Connector(
                    id=other_connector_id, institution_id=other_institution_id,
                    program_id=other_program_id, connector_key=f"other-{uuid4().hex[:8]}",
                    name="Other Monitoring Connector", status="active", revision=1,
                ),
            ])
            session.flush()

            session.add_all([
                Configuration(
                    id=config_id, institution_id=institution_id,
                    program_id=program_id, kind="policy", current_revision=3,
                    published_revision=3, created_by=user_id,
                ),
                Configuration(
                    id=other_config_id, institution_id=other_institution_id,
                    program_id=other_program_id, kind="policy", current_revision=1,
                    published_revision=1, created_by=user_id,
                ),
                ConfigurationRevision(
                    institution_id=institution_id, program_id=program_id,
                    configuration_id=config_id, revision=3, status="published",
                    content={}, content_hash="a" * 64, created_by=user_id,
                ),
                ConfigurationRevision(
                    institution_id=other_institution_id, program_id=other_program_id,
                    configuration_id=other_config_id, revision=1, status="published",
                    content={}, content_hash="b" * 64, created_by=user_id,
                ),
                ConnectorRefreshRun(
                    id=refresh_run_id, institution_id=institution_id,
                    connector_id=connector_id, requested_by=user_id, status="succeeded",
                ),
                ConnectorRefreshRun(
                    id=other_refresh_run_id, institution_id=other_institution_id,
                    connector_id=other_connector_id, requested_by=user_id,
                    status="succeeded",
                ),
            ])
            session.flush()

            session.add_all([
                SupportPolicyRun(
                    id=run_id,
                    institution_id=institution_id,
                    program_id=program_id,
                    configuration_id=config_id,
                    configuration_revision=3,
                    refresh_run_id=refresh_run_id,
                    status="completed",
                    evaluated_count=5,
                    affected_count=2,
                    result_summary={
                        "metric": "attendance_rate",
                        "mean_attendance_rate": 82.5,
                        "source_event_revision_ids": ["private-event-id"],
                        "policy_content_hash": "private-hash",
                    },
                    started_at=datetime.now(timezone.utc),
                    completed_at=datetime.now(timezone.utc),
                ),
                SupportPolicyRun(
                    institution_id=other_institution_id,
                    program_id=other_program_id,
                    configuration_id=other_config_id,
                    configuration_revision=1,
                    refresh_run_id=other_refresh_run_id,
                    status="completed",
                    evaluated_count=99,
                    affected_count=99,
                    result_summary={"metric": "other-institution-secret"},
                    started_at=datetime.now(timezone.utc),
                    completed_at=datetime.now(timezone.utc),
                ),
            ])

        response = client.get(
            "/api/v1/connector-monitoring/policy-runs",
            params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["count"] == 1
        item = body["items"][0]
        assert item["id"] == str(run_id)
        assert item["program_id"] == str(program_id)
        assert item["configuration_revision"] == 3
        assert item["evaluated_count"] == 5
        assert item["affected_count"] == 2
        assert item["result_summary"]["mean_attendance_rate"] == 82.5
        assert "source_event_revision_ids" not in response.text
        assert "private-hash" not in response.text
        assert "other-institution-secret" not in response.text

        refresh_response = client.get(
            "/api/v1/connector-refresh",
            params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
        )
        assert refresh_response.status_code == 200, refresh_response.text
        refresh_body = refresh_response.json()
        assert refresh_body["count"] == 1
        assert refresh_body["items"][0]["id"] == str(refresh_run_id)
        assert refresh_body["items"][0]["connector_id"] == str(connector_id)

    finally:
        with factory.begin() as session:
            session.query(SupportPolicyRun).filter(
                SupportPolicyRun.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(ConfigurationRevision).filter(
                ConfigurationRevision.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(Configuration).filter(
                Configuration.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(ConnectorRefreshRun).filter(
                ConnectorRefreshRun.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(Connector).filter(
                Connector.institution_id.in_(
                    [institution_id, other_institution_id]
                )
            ).delete(synchronize_session=False)
            session.query(Program).filter(
                Program.id == other_program_id
            ).delete(synchronize_session=False)
            session.query(Institution).filter_by(
                id=other_institution_id
            ).delete(synchronize_session=False)


def test_connector_refresh_rejects_cohort_restricted_operator(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()

    with factory.begin() as session:
        grant = session.query(AccessGrant).filter_by(
            institution_id=institution_id
        ).one()
        grant.cohort_id = cohort_id

    response = client.get(
        "/api/v1/connector-refresh",
        params={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "cohort_id": str(cohort_id),
        },
    )

    assert response.status_code == 404, response.text


def test_policy_runs_endpoint_rejects_non_technical_operator(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()

    with factory.begin() as session:
        grant = session.query(AccessGrant).filter_by(
            institution_id=institution_id
        ).one()
        grant.role = "counselor"

    response = client.get(
        "/api/v1/connector-monitoring/policy-runs",
        params={
                "institution_id": str(institution_id),
                "program_id": str(program_id),
                "cohort_id": str(cohort_id),
            },
    )
    assert response.status_code == 404, response.text


def test_connector_registration_requires_configuration_administrator(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context
    factory = get_session_factory()

    with factory.begin() as session:
        grant = session.query(AccessGrant).filter_by(
            institution_id=institution_id
        ).one()
        grant.role = "configuration_administrator"
        grant.cohort_id = None

    response = client.post(
        "/api/v1/connectors",
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "connector_key": f"test-{uuid4().hex[:8]}",
            "name": "API Registration Test Connector",
        },
    )

    assert response.status_code == 201, response.text
    result = response.json()
    assert result["institution_id"] == str(institution_id)
    assert result["program_id"] == str(program_id)
    assert result["status"] == "active"


def test_connector_registration_rejects_user_without_configuration_role(
    monitoring_api_context,
):
    client, institution_id, program_id, cohort_id = monitoring_api_context

    response = client.post(
        "/api/v1/connectors",
        json={
            "institution_id": str(institution_id),
            "program_id": str(program_id),
            "connector_key": f"denied-{uuid4().hex[:8]}",
            "name": "Unauthorized Test Connector",
        },
    )

    assert response.status_code == 404, response.text

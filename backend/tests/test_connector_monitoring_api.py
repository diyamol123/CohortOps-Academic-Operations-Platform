from uuid import uuid4
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.app.db.session import get_db, get_session_factory
from backend.app.models.academic import Institution
from backend.app.models.learning_events import Connector
from backend.app.models.p2_monitoring import ConnectorCheckpoint, ConnectorFeedHealth
from backend.app.models.access import AccessGrant, UserIdentity
from backend.app.security.oidc import AuthenticatedPrincipal, get_current_user


@pytest.fixture
def monitoring_api_context():
    factory = get_session_factory()
    institution_id = uuid4()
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
        session.add(
            AccessGrant(
                institution_id=institution_id,
                user_id=user_id,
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
            yield client, institution_id
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        with factory.begin() as session:
            session.query(AccessGrant).filter_by(
                institution_id=institution_id
            ).delete()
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
    client, institution_id = monitoring_api_context
    response = client.get(path, params={"institution_id": str(institution_id)})

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "count": 0}


def test_monitoring_read_endpoints_require_authentication(
    monitoring_api_context,
):
    client, institution_id = monitoring_api_context
    app.dependency_overrides.pop(get_current_user, None)

    response = client.get(
        "/api/v1/connector-monitoring/health",
        params={"institution_id": str(institution_id)},
    )

    assert response.status_code == 401



def test_monitoring_read_endpoints_reject_non_technical_operator(
    monitoring_api_context,
):
    client, institution_id = monitoring_api_context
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
            path, params={"institution_id": str(institution_id)}
        )
        assert response.status_code == 404, response.text


def test_monitoring_endpoints_isolate_institutions_and_hide_watermark(
    monitoring_api_context,
):
    client, institution_id = monitoring_api_context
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
            params={"institution_id": str(institution_id)},
        )
        assert health.status_code == 200, health.text
        health_items = health.json()["items"]
        assert [item["connector_id"] for item in health_items] == [
            str(own_connector_id)
        ]

        checkpoints = client.get(
            "/api/v1/connector-monitoring/checkpoints",
            params={"institution_id": str(institution_id)},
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
    client, institution_id = monitoring_api_context
    factory = get_session_factory()
    connector_ids = [uuid4() for _ in range(4)]
    now = datetime.now(timezone.utc)

    try:
        with factory.begin() as session:
            session.add_all([
                Connector(
                    id=connector_id,
                    institution_id=institution_id,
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
            params={"institution_id": str(institution_id)},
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

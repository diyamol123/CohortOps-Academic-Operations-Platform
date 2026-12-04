"""Security and contract tests for approved connector adapters."""

from uuid import uuid4

import pytest

from backend.app.services import connector_adapter_service as adapter


def test_secret_reference_resolves_only_institution_scoped_environment(
    monkeypatch,
):
    institution_id = uuid4()
    variable = (
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_ATTENDANCE_API"
    )
    monkeypatch.setenv(variable, "test-secret-value")

    result = adapter.resolve_secret_reference(
        f"secret-ref:{institution_id}:attendance-api",
        institution_id,
    )

    assert result == "test-secret-value"


def test_secret_reference_rejects_another_institution(monkeypatch):
    institution_id = uuid4()
    other_institution_id = uuid4()

    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="credential_scope_mismatch",
    ):
        adapter.resolve_secret_reference(
            f"secret-ref:{other_institution_id}:attendance-api",
            institution_id,
        )


def test_secret_reference_fails_when_secret_is_unavailable(monkeypatch):
    institution_id = uuid4()
    monkeypatch.delenv(
        f"COHORTOPS_SECRET_{institution_id.hex.upper()}_ATTENDANCE_API",
        raising=False,
    )

    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="credential_unavailable",
    ):
        adapter.resolve_secret_reference(
            f"secret-ref:{institution_id}:attendance-api",
            institution_id,
        )


@pytest.mark.parametrize(
    "reference",
    [
        "plain-text-secret",
        "secret-ref:not-a-uuid:attendance-api",
        "secret-ref:00000000-0000-0000-0000-000000000000:bad name",
    ],
)
def test_secret_reference_rejects_malformed_values(reference):
    with pytest.raises(adapter.ConnectorAdapterError):
        adapter.resolve_secret_reference(reference, uuid4())


def test_unregistered_adapter_is_rejected():
    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="unsupported_connector_adapter",
    ):
        adapter.execute_registered_adapter(
            institution_id=uuid4(),
            content={"adapter": "unapproved"},
            credential_binding=None,
        )


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://example.com/feed",
        "https://user:password@example.com/feed",
        "https://example.com:8443/feed",
        "https://example.com/feed#fragment",
    ],
)
def test_endpoint_rejects_unsafe_url_shapes(endpoint):
    with pytest.raises(adapter.ConnectorAdapterError):
        adapter._validate_endpoint(endpoint)


def test_endpoint_rejects_private_address(monkeypatch):
    monkeypatch.setenv("COHORTOPS_CONNECTOR_ALLOWED_HOSTS", "feed.example.com")
    monkeypatch.setattr(
        adapter.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (2, 1, 6, "", ("127.0.0.1", 443))
        ],
    )

    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="connector_host_not_allowed",
    ):
        adapter._validate_endpoint("https://feed.example.com/events")


def test_endpoint_requires_explicit_host_allowlist(monkeypatch):
    monkeypatch.delenv("COHORTOPS_CONNECTOR_ALLOWED_HOSTS", raising=False)

    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="connector_host_not_allowed",
    ):
        adapter._validate_endpoint("https://feed.example.com/events")


def test_json_feed_adapter_validates_and_returns_records(monkeypatch):
    monkeypatch.setenv("COHORTOPS_CONNECTOR_ALLOWED_HOSTS", "feed.example.com")
    monkeypatch.setattr(
        adapter.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (2, 1, 6, "", ("93.184.216.34", 443))
        ],
    )

    record = {
        "enrollment_id": str(uuid4()),
        "external_event_id": "event-001",
        "revision": 1,
        "kind": "attendance",
        "occurred_at": "2026-11-28T08:00:00+05:30",
        "provenance": {"source": "test"},
    }

    class FakeResponse:
        content = b'{"records":[]}'

        def raise_for_status(self):
            pass

        def json(self):
            return {"records": [record], "watermark": "wm-001"}

    class FakeClient:
        def __init__(self, **kwargs):
            self.options = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, endpoint, headers):
            assert endpoint == "https://feed.example.com/events"
            assert headers["Accept"] == "application/json"
            assert headers["Authorization"] == "Bearer test-token"
            assert self.options["follow_redirects"] is False
            assert self.options["trust_env"] is False
            return FakeResponse()

    monkeypatch.setattr(adapter.httpx, "Client", FakeClient)

    # Exercise the registered adapter directly with a resolved credential.
    records, watermark = adapter._json_feed_adapter(
        {
            "endpoint": "https://feed.example.com/events",
        },
        "test-token",
    )

    assert records == [record]
    assert watermark == "wm-001"


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"records": "not-a-list"},
        {"records": [], "watermark": 123},
    ],
)
def test_json_feed_adapter_rejects_malformed_payloads(
    monkeypatch, payload
):
    monkeypatch.setenv("COHORTOPS_CONNECTOR_ALLOWED_HOSTS", "feed.example.com")
    monkeypatch.setattr(
        adapter.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (2, 1, 6, "", ("93.184.216.34", 443))
        ],
    )

    class FakeResponse:
        content = b"{}"

        def raise_for_status(self):
            pass

        def json(self):
            return payload

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(adapter.httpx, "Client", FakeClient)

    with pytest.raises(adapter.ConnectorAdapterError):
        adapter._json_feed_adapter(
            {"endpoint": "https://feed.example.com/events"},
            None,
        )


def test_fixture_adapter_returns_only_explicit_synthetic_records():
    institution_id = uuid4()
    enrollment_id = uuid4()

    record = {
        "enrollment_id": str(enrollment_id),
        "external_event_id": "fixture:attendance-001",
        "revision": 1,
        "kind": "attendance",
        "occurred_at": "2026-11-28T08:00:00+05:30",
        "provenance": {"source": "synthetic_fixture"},
    }

    records, watermark = adapter.execute_registered_adapter(
        institution_id=institution_id,
        content={
            "adapter": "fixture",
            "synthetic_fixture": True,
            "records": [record],
            "watermark": "fixture-watermark-001",
        },
        credential_binding=None,
    )

    assert records == [record]
    assert watermark == "fixture-watermark-001"


def test_fixture_adapter_rejects_missing_synthetic_declaration():
    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="synthetic_fixture_required",
    ):
        adapter.execute_registered_adapter(
            institution_id=uuid4(),
            content={
                "adapter": "fixture",
                "records": [],
            },
            credential_binding=None,
        )


def test_fixture_adapter_rejects_credentials():
    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="fixture_credentials_not_supported",
    ):
        adapter.execute_registered_adapter(
            institution_id=uuid4(),
            content={
                "adapter": "fixture",
                "synthetic_fixture": True,
                "records": [],
            },
            credential_binding="secret-ref:00000000-0000-0000-0000-000000000000:test",
        )


def test_fixture_adapter_defers_individual_record_validation():
    record = {
        "enrollment_id": str(uuid4()),
        "external_event_id": "real-source-event-001",
        "revision": 1,
        "kind": "attendance",
        "occurred_at": "2026-11-28T08:00:00+05:30",
        "provenance": {"source": "synthetic_fixture"},
    }

    records, watermark = adapter.execute_registered_adapter(
        institution_id=uuid4(),
        content={
            "adapter": "fixture",
            "synthetic_fixture": True,
            "records": [record],
        },
        credential_binding=None,
    )

    assert records == [record]
    assert watermark is None



def test_live_json_feed_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("COHORTOPS_LIVE_CONNECTORS_ENABLED", raising=False)
    with pytest.raises(adapter.ConnectorAdapterError, match="live_connector_execution_disabled"):
        adapter.execute_registered_adapter(
            institution_id=uuid4(),
            content={"adapter": "json_feed", "endpoint": "https://feed.example.com/events"},
            credential_binding=None,
        )


def test_live_json_feed_can_only_be_enabled_explicitly(monkeypatch):
    monkeypatch.setenv("COHORTOPS_LIVE_CONNECTORS_ENABLED", "false")
    with pytest.raises(adapter.ConnectorAdapterError, match="live_connector_execution_disabled"):
        adapter.execute_registered_adapter(
            institution_id=uuid4(),
            content={"adapter": "json_feed", "endpoint": "https://feed.example.com/events"},
            credential_binding=None,
        )


def test_fixture_adapter_uses_previous_watermark_as_next_batch_cursor():
    institution_id = uuid4()
    first_record = {"external_event_id": "fixture:first"}
    second_record = {"external_event_id": "fixture:second"}

    records, watermark = adapter.execute_registered_adapter(
        institution_id=institution_id,
        content={
            "adapter": "fixture",
            "synthetic_fixture": True,
            "records": [first_record],
            "watermark": "cursor-1",
            "cursor_batches": {
                "cursor-1": {
                    "records": [second_record],
                    "watermark": "cursor-2",
                }
            },
        },
        credential_binding=None,
    )
    assert records == [first_record]
    assert watermark == "cursor-1"

    records, watermark = adapter.execute_registered_adapter(
        institution_id=institution_id,
        content={
            "adapter": "fixture",
            "synthetic_fixture": True,
            "records": [first_record],
            "watermark": "cursor-1",
            "cursor_batches": {
                "cursor-1": {
                    "records": [second_record],
                    "watermark": "cursor-2",
                }
            },
        },
        credential_binding=None,
        cursor="cursor-1",
    )
    assert records == [second_record]
    assert watermark == "cursor-2"


def test_fixture_adapter_rejects_unknown_cursor():
    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="fixture_cursor_batch_missing",
    ):
        adapter.execute_registered_adapter(
            institution_id=uuid4(),
            content={
                "adapter": "fixture",
                "synthetic_fixture": True,
                "records": [],
                "watermark": "cursor-1",
                "cursor_batches": {},
            },
            credential_binding=None,
            cursor="unknown-cursor",
        )


def test_json_feed_requires_configured_cursor_parameter(monkeypatch):
    with pytest.raises(
        adapter.ConnectorAdapterError,
        match="connector_cursor_strategy_missing",
    ):
        adapter._json_feed_adapter(
            {"endpoint": "https://feed.example.com/events"},
            None,
            cursor="opaque-watermark",
        )

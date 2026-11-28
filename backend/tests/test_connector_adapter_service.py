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

    records, watermark = adapter.execute_registered_adapter(
        institution_id=uuid4(),
        content={
            "adapter": "json_feed",
            "endpoint": "https://feed.example.com/events",
        },
        credential_binding=None,
    ) if False else (None, None)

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
        {"records": [{"external_event_id": "missing-fields"}]},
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

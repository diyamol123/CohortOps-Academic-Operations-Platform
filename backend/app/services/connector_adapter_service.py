"""Approved connector adapters and institution-scoped secret resolution."""

import ipaddress
import json
import os
import re
import socket
from urllib.parse import urlparse
from uuid import UUID

import httpx


class ConnectorAdapterError(Exception):
    """Safe, non-sensitive connector execution error."""


def resolve_secret_reference(reference: str | None, institution_id: UUID):
    """Resolve only institution-bound environment secret references.

    Format:
        secret-ref:<institution-uuid>:<secret-name>

    Environment variable:
        COHORTOPS_SECRET_<INSTITUTION_UUID_WITHOUT_HYPHENS>_<SECRET_NAME>
    """
    if not reference:
        return None

    match = re.fullmatch(
        r"secret-ref:([0-9a-fA-F-]{36}):([A-Za-z][A-Za-z0-9_-]{0,79})",
        reference,
    )
    if not match:
        raise ConnectorAdapterError("invalid_credential_reference")

    reference_institution = UUID(match.group(1))
    if reference_institution != institution_id:
        raise ConnectorAdapterError("credential_scope_mismatch")

    institution_key = institution_id.hex.upper()
    secret_key = re.sub(r"[^A-Za-z0-9]", "_", match.group(2)).upper()
    variable = f"COHORTOPS_SECRET_{institution_key}_{secret_key}"

    value = os.environ.get(variable)
    if not value:
        raise ConnectorAdapterError("credential_unavailable")

    return value


def _allowed_host(hostname: str):
    allowed = {
        item.strip().lower()
        for item in os.getenv("COHORTOPS_CONNECTOR_ALLOWED_HOSTS", "").split(",")
        if item.strip()
    }

    if not allowed or hostname.lower() not in allowed:
        raise ConnectorAdapterError("connector_host_not_allowed")

    try:
        addresses = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise ConnectorAdapterError("connector_host_unavailable") from None

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise ConnectorAdapterError("connector_host_not_allowed")


def _validate_endpoint(endpoint: str):
    parsed = urlparse(endpoint)

    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or parsed.fragment
    ):
        raise ConnectorAdapterError("invalid_connector_endpoint")

    _allowed_host(parsed.hostname)
    return endpoint


def _json_feed_adapter(
    content: dict, credential: str | None, cursor: str | None = None
):
    endpoint = content.get("endpoint")
    if not isinstance(endpoint, str):
        raise ConnectorAdapterError("connector_endpoint_missing")

    params = None
    if cursor is not None:
        cursor_parameter = content.get("cursor_parameter")
        if (
            not isinstance(cursor_parameter, str)
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", cursor_parameter)
        ):
            raise ConnectorAdapterError("connector_cursor_strategy_missing")
        params = {cursor_parameter: cursor}
    endpoint = _validate_endpoint(endpoint)
    headers = {"Accept": "application/json"}
    if credential:
        headers["Authorization"] = f"Bearer {credential}"
    try:
        with httpx.Client(
            timeout=httpx.Timeout(15.0, connect=5.0),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            if params is None:
                response = client.get(endpoint, headers=headers)
            else:
                response = client.get(endpoint, headers=headers, params=params)
            response.raise_for_status()
            if len(response.content) > 5_000_000:
                raise ConnectorAdapterError("connector_response_too_large")
            payload = response.json()
    except ConnectorAdapterError:
        raise
    except (httpx.HTTPError, ValueError):
        raise ConnectorAdapterError("connector_source_unavailable") from None

    if not isinstance(payload, dict):
        raise ConnectorAdapterError("invalid_connector_payload")

    records = payload.get("records")
    watermark = payload.get("watermark")

    if not isinstance(records, list) or len(records) > 5000:
        raise ConnectorAdapterError("invalid_connector_records")

    if watermark is not None and (
        not isinstance(watermark, str) or len(watermark) > 500
    ):
        raise ConnectorAdapterError("invalid_connector_watermark")

    # Individual records are validated by the worker so malformed records
    # can be quarantined without discarding valid records in the same batch.
    return records, watermark


def _fixture_adapter(
    content: dict, credential: str | None, cursor: str | None = None
):
    """Return explicitly declared synthetic records without network access."""
    if credential is not None:
        raise ConnectorAdapterError("fixture_credentials_not_supported")

    if content.get("synthetic_fixture") is not True:
        raise ConnectorAdapterError("synthetic_fixture_required")

    batch = content
    if cursor is not None:
        batches = content.get("cursor_batches")
        if not isinstance(batches, dict) or cursor not in batches:
            raise ConnectorAdapterError("fixture_cursor_batch_missing")
        batch = batches[cursor]
        if not isinstance(batch, dict):
            raise ConnectorAdapterError("invalid_fixture_cursor_batch")

    records = batch.get("records")
    watermark = batch.get("watermark")

    if not isinstance(records, list) or len(records) > 5000:
        raise ConnectorAdapterError("invalid_fixture_records")

    if watermark is not None and (
        not isinstance(watermark, str) or len(watermark) > 500
    ):
        raise ConnectorAdapterError("invalid_fixture_watermark")

    # Keep the explicit synthetic-fixture declaration and credential
    # restrictions above. Validate individual records in the worker so
    # malformed fixture records can be quarantined independently.
    return records, watermark


ADAPTER_REGISTRY = {
    "json_feed": _json_feed_adapter,
    "fixture": _fixture_adapter,
}


def execute_registered_adapter(
    *,
    institution_id: UUID,
    content: dict,
    credential_binding: str | None,
    cursor: str | None = None,
):
    """Execute only an explicitly registered adapter."""
    if not isinstance(content, dict):
        raise ConnectorAdapterError("invalid_connector_configuration")

    adapter_name = content.get("adapter")
    adapter = ADAPTER_REGISTRY.get(adapter_name)
    if adapter_name == "json_feed" and os.getenv(
        "COHORTOPS_LIVE_CONNECTORS_ENABLED", "false"
    ).strip().lower() not in {"1", "true", "yes"}:
        raise ConnectorAdapterError("live_connector_execution_disabled")

    if adapter is None:
        raise ConnectorAdapterError("unsupported_connector_adapter")

    if adapter_name == "fixture" and credential_binding is not None:
        raise ConnectorAdapterError("fixture_credentials_not_supported")

    credential = (
        None
        if adapter_name == "fixture"
        else resolve_secret_reference(credential_binding, institution_id)
    )

    return adapter(content, credential, cursor)

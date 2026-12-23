"""Controlled outreach channel validation, testing, dispatch, and reconciliation."""

from fnmatch import fnmatchcase
import hashlib
import os
import re
from uuid import UUID

from backend.app.services.connector_adapter_service import (
    ConnectorAdapterError,
    _validate_endpoint,
    resolve_secret_reference,
)


ALLOWED_OUTREACH_CHANNELS = {"synthetic_outreach", "email", "sms"}
ALLOWED_OUTREACH_ADAPTERS = {"synthetic_controlled", "controlled_http"}
ALLOWED_CONSENT_POLICIES = {"required", "not_required"}
SYNTHETIC_SUFFIXES = (".example", ".example.com", ".example.org", ".example.net", ".test", ".invalid", ".local")


class P4OutreachError(Exception):
    """Safe non-sensitive outreach failure."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        super().__init__(message or code)


class P4OutreachTimeoutError(P4OutreachError):
    """Timeout or ambiguous acknowledgement after adapter acceptance."""

    def __init__(
        self,
        code: str = "provider_timeout_after_acceptance",
        *,
        provider_correlation_id: str | None = None,
    ):
        self.provider_correlation_id = provider_correlation_id
        super().__init__(code, code)


def is_synthetic_destination(value: str) -> bool:
    """Restrict test and demo destinations to reserved synthetic namespaces."""
    if not isinstance(value, str):
        return False
    normalized = value.strip().lower()
    if not normalized or len(normalized) > 200 or any(ch.isspace() for ch in normalized):
        return False
    if normalized.startswith("synthetic:"):
        return len(normalized) > len("synthetic:")
    if "@" in normalized:
        local, _, domain = normalized.partition("@")
        if not local or not domain:
            return False
        return any(domain == s.lstrip(".") or domain.endswith(s) for s in SYNTHETIC_SUFFIXES)
    return False


def destination_matches_allowlist(destination: str, allowlist: list[str]) -> bool:
    """Confirm destination matches at least one configured synthetic allowlist rule."""
    normalized = destination.strip().lower()
    if not is_synthetic_destination(normalized):
        return False
    return any(fnmatchcase(normalized, pattern.strip().lower()) for pattern in allowlist)


def validate_outreach_configuration(content, program_id) -> dict:
    """Validate outreach channel, consent policy, playbooks, and escalation rules."""
    if not isinstance(content, dict):
        raise ValueError("Outreach configuration content must be an object.")

    required = {
        "channel",
        "adapter",
        "approved_sender",
        "program_scope",
        "consent_policy",
        "template_version",
        "allowed_test_destinations",
        "playbooks",
        "escalation_policy",
        "enabled",
    }
    optional = {"endpoint"}
    keys = set(content)
    if not required.issubset(keys) or not keys.issubset(required | optional):
        raise ValueError("Outreach configuration fields do not match supported schema.")

    if not isinstance(content["enabled"], bool):
        raise ValueError("Outreach enabled flag must be a boolean.")

    channel = content["channel"]
    if not isinstance(channel, str) or channel not in ALLOWED_OUTREACH_CHANNELS:
        raise ValueError("Outreach channel is invalid.")

    adapter = content["adapter"]
    if not isinstance(adapter, str) or adapter not in ALLOWED_OUTREACH_ADAPTERS:
        raise ValueError("Outreach adapter is invalid.")

    sender = content["approved_sender"]
    if (
        not isinstance(sender, str)
        or not sender.strip()
        or len(sender.strip()) > 120
        or any(ch.isspace() for ch in sender.strip())
    ):
        raise ValueError("Outreach approved_sender is invalid.")

    try:
        expected_program = str(UUID(str(program_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Outreach program_scope is invalid.") from None
    if content["program_scope"] != expected_program:
        raise ValueError("Outreach program_scope must match the configuration program.")

    consent_policy = content["consent_policy"]
    if consent_policy not in ALLOWED_CONSENT_POLICIES:
        raise ValueError("Outreach consent_policy must be 'required' or 'not_required'.")

    template_version = content["template_version"]
    if not isinstance(template_version, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", template_version
    ):
        raise ValueError("Outreach template_version is invalid.")

    destinations = content["allowed_test_destinations"]
    if (
        not isinstance(destinations, list)
        or not 1 <= len(destinations) <= 50
        or any(not is_synthetic_destination(item) for item in destinations)
    ):
        raise ValueError(
            "Outreach allowed_test_destinations must contain 1–50 reserved synthetic destinations."
        )

    endpoint = content.get("endpoint")
    if adapter == "synthetic_controlled" and endpoint is not None:
        raise ValueError("Synthetic outreach adapter must not specify a network endpoint.")
    if adapter == "controlled_http":
        if not isinstance(endpoint, str) or not endpoint.strip():
            raise ValueError("Controlled HTTP adapter requires an https endpoint.")

    playbooks = content["playbooks"]
    if not isinstance(playbooks, dict) or not 1 <= len(playbooks) <= 20:
        raise ValueError("Outreach playbooks must declare 1–20 scoped playbooks.")

    for key, spec in playbooks.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key):
            raise ValueError("Playbook key is invalid.")
        if not isinstance(spec, dict):
            raise ValueError("Each playbook specification must be an object.")
        if set(spec) != {
            "title",
            "intervention_type",
            "requires_consent",
            "follow_up_days",
            "message_template",
        }:
            raise ValueError(f"Playbook '{key}' fields do not match supported schema.")
        if not isinstance(spec["title"], str) or not 1 <= len(spec["title"].strip()) <= 120:
            raise ValueError(f"Playbook '{key}' title is invalid.")
        if (
            not isinstance(spec["intervention_type"], str)
            or not 1 <= len(spec["intervention_type"].strip()) <= 80
        ):
            raise ValueError(f"Playbook '{key}' intervention_type is invalid.")
        if not isinstance(spec["requires_consent"], bool):
            raise ValueError(f"Playbook '{key}' requires_consent must be boolean.")
        days = spec["follow_up_days"]
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 90:
            raise ValueError(f"Playbook '{key}' follow_up_days must be 0–90.")
        msg = spec["message_template"]
        if not isinstance(msg, str) or not 1 <= len(msg.strip()) <= 500:
            raise ValueError(f"Playbook '{key}' message_template is invalid.")

    escalation = content["escalation_policy"]
    if not isinstance(escalation, dict) or set(escalation) != {
        "overdue_threshold_hours",
        "max_active_cases_per_counselor",
        "eligible_teams",
        "auto_escalation_enabled",
    }:
        raise ValueError("Outreach escalation_policy fields do not match supported schema.")

    overdue_hours = escalation["overdue_threshold_hours"]
    max_cases = escalation["max_active_cases_per_counselor"]
    eligible_teams = escalation["eligible_teams"]
    if isinstance(overdue_hours, bool) or not isinstance(overdue_hours, int) or not 1 <= overdue_hours <= 720:
        raise ValueError("escalation_policy.overdue_threshold_hours must be 1–720.")
    if isinstance(max_cases, bool) or not isinstance(max_cases, int) or not 1 <= max_cases <= 200:
        raise ValueError("escalation_policy.max_active_cases_per_counselor must be 1–200.")
    if (
        not isinstance(eligible_teams, list)
        or not 1 <= len(eligible_teams) <= 50
        or any(not isinstance(t, str) or not 1 <= len(t.strip()) <= 100 for t in eligible_teams)
    ):
        raise ValueError("escalation_policy.eligible_teams must contain 1–50 team identifiers.")
    if escalation["auto_escalation_enabled"] is not False:
        raise ValueError("Autonomous escalation is excluded; auto_escalation_enabled must be false.")

    return content


def test_outreach_configuration(
    *,
    institution_id: UUID,
    program_id: UUID,
    content: dict,
    credential_binding: str | None,
) -> dict:
    """Validate outreach configuration, credential binding, and synthetic destination."""
    validated = validate_outreach_configuration(content, program_id)
    credential_verified = False
    if credential_binding:
        resolve_secret_reference(credential_binding, institution_id)
        credential_verified = True
    elif validated["adapter"] == "controlled_http":
        raise ConnectorAdapterError("outreach_credential_binding_required")
    if validated["adapter"] == "controlled_http":
        _validate_endpoint(validated["endpoint"])
    sample_destination = validated["allowed_test_destinations"][0]
    if not destination_matches_allowlist(sample_destination, validated["allowed_test_destinations"]):
        raise ConnectorAdapterError("outreach_test_destination_invalid")
    return {
        "adapter": validated["adapter"],
        "channel": validated["channel"],
        "approved_sender": validated["approved_sender"],
        "test_destination": sample_destination,
        "consent_policy": validated["consent_policy"],
        "template_version": validated["template_version"],
        "playbook_count": len(validated["playbooks"]),
        "credential_verified": credential_verified,
        "credential_mode": "secret_ref" if credential_verified else "synthetic_local",
        "external_send_executed": False,
    }


def dispatch_to_outreach_channel(
    *,
    provider_idempotency_key: str,
    channel: str,
    adapter: str,
    approved_sender: str,
    recipient_destination: str,
    allowed_test_destinations: list[str],
    template_version: str,
    playbook_key: str,
    credential: str | None,
    endpoint: str | None = None,
) -> dict:
    """Execute one controlled, non-autonomous outreach delivery attempt."""
    if not destination_matches_allowlist(recipient_destination, allowed_test_destinations):
        raise P4OutreachError("destination_not_allowed")

    if adapter == "controlled_http":
        if not credential:
            raise P4OutreachError("credential_unavailable")
        if os.getenv("COHORTOPS_LIVE_OUTREACH_ENABLED", "false").strip().lower() not in {
            "1",
            "true",
            "yes",
        }:
            raise P4OutreachError("live_outreach_execution_disabled")
        _validate_endpoint(endpoint or "")
        raise P4OutreachError("controlled_http_adapter_unconfigured")

    if adapter != "synthetic_controlled":
        raise P4OutreachError("unsupported_outreach_adapter")

    digest = hashlib.sha256(
        f"{provider_idempotency_key}:{channel}:{recipient_destination}:{template_version}:{playbook_key}".encode("utf-8")
    ).hexdigest()[:16]
    return {
        "status": "confirmed",
        "provider_correlation_id": f"syn-{digest}",
        "provider_idempotency_key": provider_idempotency_key,
        "channel": channel,
        "adapter": adapter,
        "approved_sender": approved_sender,
    }


def reconcile_outreach_channel(
    *,
    provider_idempotency_key: str,
    provider_correlation_id: str | None,
    adapter: str,
    credential: str | None,
    endpoint: str | None = None,
) -> dict:
    """Query controlled provider status for an unknown-delivery target."""
    if adapter != "synthetic_controlled":
        if not credential:
            raise P4OutreachError("credential_unavailable")
        return {"status": "unknown", "provider_correlation_id": provider_correlation_id}
    if provider_correlation_id and provider_correlation_id.startswith("syn-"):
        return {
            "status": "confirmed",
            "provider_correlation_id": provider_correlation_id,
            "provider_idempotency_key": provider_idempotency_key,
        }
    return {
        "status": "unknown",
        "provider_correlation_id": provider_correlation_id,
        "provider_idempotency_key": provider_idempotency_key,
    }

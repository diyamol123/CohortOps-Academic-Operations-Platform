"""Version-bound configuration lifecycle and audit operations."""

import hashlib
import json
import uuid

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.app.db.session import get_session_factory
from backend.app.models.academic import Program

from backend.app.models.configuration import (
    Configuration,
    ConfigurationRevision,
    ConfigurationEvent,
)
from backend.app.services.scope_service import scope_allows
from backend.app.services.policy_service import validate_support_policy
from backend.app.services.connector_adapter_service import ConnectorAdapterError, execute_registered_adapter
from backend.app.services.p4_outreach_adapter import (
    test_outreach_configuration,
    validate_outreach_configuration,
)


FORBIDDEN_KEYS = {
    "password", "secret", "token", "api_key", "apikey",
    "private_key", "credential_value", "access_token",
}


def _now():
    return datetime.now(timezone.utc)


def _check_access(access, institution_id, program_id):
    if not scope_allows(
        access,
        institution_id=institution_id,
        program_id=program_id,
        required_roles={"configuration_administrator"},
    ):
        raise PermissionError("Configuration administration is not permitted.")


def _validate_credential_binding(value, institution_id):
    """Accept only secret references owned by the configuration institution."""
    if value is None:
        return

    import re

    match = re.fullmatch(
        r"secret-ref:([0-9a-fA-F-]{36}):([A-Za-z][A-Za-z0-9_-]{0,79})",
        value if isinstance(value, str) else "",
    )
    if match is None:
        raise ValueError(
            "Credential binding must be a valid institution-bound secret reference."
        )

    try:
        reference_institution = uuid.UUID(match.group(1))
        expected_institution = uuid.UUID(str(institution_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Credential binding institution is invalid.")

    if reference_institution != expected_institution:
        raise ValueError(
            "Credential binding must belong to the configuration institution."
        )


def _validate_content(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                raise ValueError(
                    "Configuration must use secret references, not secret values."
                )
            _validate_content(child)
    elif isinstance(value, list):
        for child in value:
            _validate_content(child)


def _validate_connector_mappings(content):
    """Validate canonical event fields mapped to source field names."""
    mappings = content.get("field_mappings", {})
    if not isinstance(mappings, dict):
        raise ValueError("Connector field_mappings must be an object.")

    allowed_targets = {
        "enrollment_id",
        "external_student_id",
        "external_event_id",
        "revision",
        "kind",
        "occurred_at",
        "provenance",
        "attendance_rate",
        "missed_submissions",
    }

    for target, source in mappings.items():
        if target not in allowed_targets:
            raise ValueError("Connector mapping contains an unsupported target field.")
        if (
            not isinstance(source, str)
            or not source
            or len(source) > 100
            or not source.replace("_", "").isalnum()
        ):
            raise ValueError("Connector mapping source fields must be simple field names.")

    if "enrollment_id" in mappings and "external_student_id" in mappings:
        raise ValueError(
            "Map either enrollment_id or external_student_id, not both."
        )



MODEL_CAPABILITIES = {
    "cohort_investigation",
    "learner_case_preparation",
    "outcome_review",
}

MODEL_DATA_CATEGORIES = {
    "cohort_metrics",
    "cohort_membership",
    "activity_timeline",
    "redacted_notes",
    "case_history",
    "intervention_outcomes",
}


def _validate_model_profile(content, program_id):
    """Validate a disabled P3 model profile without contacting a provider."""
    import re

    if not isinstance(content, dict):
        raise ValueError("Model configuration content must be an object.")

    required = {
        "provider",
        "deployment",
        "enabled",
        "allowed_capabilities",
        "program_scope",
        "data_categories",
        "timeout_seconds",
        "max_tool_calls",
        "max_context_items",
    }

    if set(content) != required:
        raise ValueError("Model profile fields do not match the supported schema.")

    identifier_pattern = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")

    for field in ("provider", "deployment"):
        value = content[field]
        if not isinstance(value, str) or not identifier_pattern.fullmatch(value):
            raise ValueError(f"Model profile {field} is invalid.")

    if not isinstance(content["enabled"], bool):
        raise ValueError("Model profile enabled must be a boolean.")

    capabilities = content["allowed_capabilities"]
    if (
        not isinstance(capabilities, list)
        or not capabilities
        or len(capabilities) != len(set(capabilities))
        or not all(
            isinstance(item, str) and item in MODEL_CAPABILITIES
            for item in capabilities
        )
    ):
        raise ValueError("Model profile capabilities are invalid.")

    try:
        expected_program = str(uuid.UUID(str(program_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Model profile program scope is invalid.") from None

    if content["program_scope"] != expected_program:
        raise ValueError("Model profile program scope does not match its configuration.")

    categories = content["data_categories"]
    if (
        not isinstance(categories, list)
        or not categories
        or len(categories) != len(set(categories))
        or not all(
            isinstance(item, str) and item in MODEL_DATA_CATEGORIES
            for item in categories
        )
    ):
        raise ValueError("Model profile data categories are invalid.")

    limits = {
        "timeout_seconds": (1, 30),
        "max_tool_calls": (1, 5),
        "max_context_items": (1, 100),
    }

    for field, (minimum, maximum) in limits.items():
        value = content[field]
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not minimum <= value <= maximum
        ):
            raise ValueError(f"Model profile {field} is outside the allowed limits.")


def _content_hash(content):
    encoded = json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _event(session, config, actor_id, action, revision, detail=None):
    session.add(
        ConfigurationEvent(
            institution_id=config.institution_id,
            program_id=config.program_id,
            configuration_id=config.id,
            revision=revision,
            actor_id=actor_id,
            action=action,
            correlation_id=uuid.uuid4(),
            decision_at=_now(),
            detail=detail or {},
        )
    )


def _locked_configuration(session, configuration_id):
    config = session.scalar(
        select(Configuration)
        .where(Configuration.id == configuration_id)
        .with_for_update()
    )
    if config is None:
        raise LookupError("Configuration not found.")
    return config


def create_configuration(
    session: Session, *, access, actor_id, institution_id,
    program_id, kind, content, credential_binding=None
):
    _check_access(access, institution_id, program_id)
    _validate_content(content)

    if kind not in {"model", "connector", "policy", "outreach"}:
        raise ValueError("Unsupported configuration type.")

    if kind == "connector":
        if not isinstance(content, dict):
            raise ValueError("Connector configuration content must be an object.")
        _validate_connector_mappings(content)
    elif kind == "model":
        _validate_model_profile(content, program_id)
    elif kind == "outreach":
        validate_outreach_configuration(content, program_id)

    _validate_credential_binding(credential_binding, institution_id)

    config = Configuration(
        institution_id=institution_id,
        program_id=program_id,
        kind=kind,
        current_revision=1,
        published_revision=None,
        created_by=actor_id,
    )
    session.add(config)
    session.flush()

    revision = ConfigurationRevision(
        institution_id=institution_id,
        program_id=program_id,
        configuration_id=config.id,
        revision=1,
        status="draft",
        content=content,
        content_hash=_content_hash(content),
        credential_binding=credential_binding,
        created_by=actor_id,
    )
    session.add(revision)
    _event(session, config, actor_id, "created", 1)
    session.flush()
    return config, revision


def update_draft(
    session: Session, *, access, actor_id, configuration_id,
    expected_revision, content, credential_binding=None,
    preserve_credential_binding=False,
):
    _validate_content(content)
    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.kind == "connector":
        if not isinstance(content, dict):
            raise ValueError("Connector configuration content must be an object.")
        _validate_connector_mappings(content)
    elif config.kind == "model":
        _validate_model_profile(content, config.program_id)
    elif config.kind == "outreach":
        validate_outreach_configuration(content, config.program_id)

    if config.current_revision != expected_revision:
        raise ValueError("Configuration revision conflict.")

    previous = session.scalar(
        select(ConfigurationRevision).where(
            ConfigurationRevision.configuration_id == config.id,
            ConfigurationRevision.revision == expected_revision,
        )
    )
    if previous is None:
        raise LookupError("Current configuration revision not found.")

    if previous.status == "published":
        raise ValueError("Create a new draft from the published configuration first.")

    if preserve_credential_binding and credential_binding is None:
        credential_binding = previous.credential_binding

    _validate_credential_binding(credential_binding, config.institution_id)

    previous.status = "superseded"
    new_number = expected_revision + 1
    config.current_revision = new_number
    config.updated_at = _now()

    revision = ConfigurationRevision(
        institution_id=config.institution_id,
        program_id=config.program_id,
        configuration_id=config.id,
        revision=new_number,
        status="draft",
        content=content,
        content_hash=_content_hash(content),
        credential_binding=credential_binding,
        created_by=actor_id,
    )
    session.add(revision)
    _event(session, config, actor_id, "created", new_number)
    session.flush()
    return config, revision


def test_configuration(
    session: Session, *, access, actor_id, configuration_id,
    expected_revision
):
    """Run server-controlled checks; never trust a caller-supplied pass flag."""
    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.current_revision != expected_revision:
        raise ValueError("Configuration revision conflict.")

    revision = session.scalar(
        select(ConfigurationRevision)
        .where(
            ConfigurationRevision.configuration_id == config.id,
            ConfigurationRevision.revision == expected_revision,
        )
        .with_for_update()
    )

    if revision is None or revision.status != "draft":
        raise ValueError("Only the current draft can be tested.")

    passed = False
    checks = []
    diagnostics = {
        "checks": checks,
        "message": "Configuration test did not pass.",
        "adapter": config.kind,
    }

    try:
        _validate_content(revision.content)
        checks.append("content_secret_scan")

        actual_hash = _content_hash(revision.content)
        if actual_hash != revision.content_hash:
            raise ValueError("Configuration content hash mismatch.")
        checks.append("content_hash")

        if not isinstance(revision.content, dict):
            raise ValueError("Configuration content must be a JSON object.")

        content = revision.content

        if config.kind == "model":
            _validate_model_profile(content, config.program_id)
            checks.append("model_profile_schema")
            checks.append("model_profile_enabled_state")
            passed = True
            diagnostics = {
                "checks": checks,
                "message": (
                    "Model profile validation passed; "
                    "no provider was contacted."
                ),
                "adapter": "model",
                "enabled": content["enabled"],
                "provider_execution": False,
                "provider_approval": "not_verified",
            }

        elif config.kind == "policy":
            validate_support_policy(content)
            checks.append("support_policy_schema")
            passed = True
            diagnostics = {
                "checks": checks,
                "message": "Support policy validation passed.",
                "adapter": "policy",
            }

        elif config.kind == "connector":
            _validate_connector_mappings(content)
            checks.append("connector_field_mappings")

            if not (
                isinstance(content.get("connector_key"), str)
                or isinstance(content.get("connector_id"), str)
            ):
                raise ValueError("Connector key or connector ID is required.")

            records, watermark = execute_registered_adapter(
                institution_id=config.institution_id,
                content=content,
                credential_binding=revision.credential_binding,
            )

            checks.append("registered_adapter")
            checks.append("connector_source_test")
            passed = True
            diagnostics = {
                "checks": checks,
                "message": "Connector source test passed.",
                "adapter": content.get("adapter"),
                "records_available": len(records),
                "watermark_available": watermark is not None,
            }

        elif config.kind == "outreach":
            outreach_result = test_outreach_configuration(
                institution_id=config.institution_id,
                program_id=config.program_id,
                content=content,
                credential_binding=revision.credential_binding,
            )
            checks.extend(["outreach_schema", "credential_binding", "synthetic_test_destination"])
            passed = True
            diagnostics = {
                "checks": checks,
                "message": "Outreach channel binding and synthetic test destination verified.",
                **outreach_result,
            }

        else:
            raise ConnectorAdapterError("configuration_test_not_supported")

    except (ValueError, ConnectorAdapterError) as exc:
        diagnostics = {
            "checks": checks,
            "message": str(exc)[:200],
            "adapter": config.kind,
        }

    revision.status = "tested" if passed else "draft"
    revision.tested_at = _now()
    revision.tested_by = actor_id
    revision.test_result = {
        "passed": passed,
        "diagnostics": diagnostics,
    }

    _event(
        session, config, actor_id, "tested", expected_revision,
        {"passed": passed, "checks": checks},
    )
    session.flush()
    return revision


def publish_configuration(
    session: Session, *, access, actor_id, configuration_id,
    expected_revision
):
    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.current_revision != expected_revision:
        raise ValueError("Configuration revision conflict.")

    revision = session.scalar(
        select(ConfigurationRevision)
        .where(
            ConfigurationRevision.configuration_id == config.id,
            ConfigurationRevision.revision == expected_revision,
        )
        .with_for_update()
    )
    if (
        revision is None
        or revision.status != "tested"
        or revision.tested_at is None
        or revision.tested_by is None
        or not revision.test_result
        or revision.test_result.get("passed") is not True
    ):
        raise ValueError("The exact current revision must pass testing before publication.")

    if config.kind == "model" and revision.content.get("enabled") is True:
        approval = _latest_provider_approval(session, config, expected_revision)
        if (
            approval is None
            or approval.action != "approved"
            or approval.content_hash != revision.content_hash
            or (
                approval.expires_at is not None
                and approval.expires_at <= _now()
            )
        ):
            raise ValueError(
                "Enabled model publication requires active approval for this exact revision."
            )

    if config.published_revision is not None:
        previous = session.scalar(
            select(ConfigurationRevision).where(
                ConfigurationRevision.configuration_id == config.id,
                ConfigurationRevision.revision == config.published_revision,
            )
        )
        if previous is not None:
            previous.status = "superseded"

    revision.status = "published"
    config.published_revision = expected_revision
    config.updated_at = _now()

    _event(session, config, actor_id, "published", expected_revision)
    session.flush()
    return config, revision


def rollback_configuration(
    session: Session, *, access, actor_id, configuration_id,
    target_revision, expected_revision
):
    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.current_revision != expected_revision:
        raise ValueError("Configuration revision conflict.")

    target = session.scalar(
        select(ConfigurationRevision).where(
            ConfigurationRevision.configuration_id == config.id,
            ConfigurationRevision.revision == target_revision,
        )
    )
    if target is None or target_revision == config.current_revision:
        raise ValueError("Rollback target revision is invalid.")

    _validate_credential_binding(target.credential_binding, config.institution_id)
    new_number = expected_revision + 1
    revision = ConfigurationRevision(
        institution_id=config.institution_id,
        program_id=config.program_id,
        configuration_id=config.id,
        revision=new_number,
        status="draft",
        content=target.content,
        content_hash=target.content_hash,
        credential_binding=target.credential_binding,
        created_by=actor_id,
    )
    config.current_revision = new_number
    config.updated_at = _now()
    session.add(revision)

    _event(
        session, config, actor_id, "rollback", new_number,
        {"source_revision": target_revision},
    )
    session.flush()
    return config, revision



def is_model_configuration_active(
    *,
    configuration_id,
    revision_number,
    content_hash,
    institution_id,
    program_id,
) -> bool:
    """Fail closed unless the exact enabled model revision remains published."""
    try:
        config_id = uuid.UUID(str(configuration_id))
        institution = uuid.UUID(str(institution_id))
        program = uuid.UUID(str(program_id))

        with get_session_factory()() as session:
            row = session.execute(
                select(Configuration, ConfigurationRevision)
                .join(
                    ConfigurationRevision,
                    ConfigurationRevision.configuration_id == Configuration.id,
                )
                .join(
                    Program,
                    (Program.id == Configuration.program_id)
                    & (Program.institution_id == Configuration.institution_id),
                )
                .where(
                    Configuration.id == config_id,
                    Configuration.institution_id == institution,
                    Configuration.program_id == program,
                    Configuration.kind == "model",
                    Configuration.published_revision == revision_number,
                    ConfigurationRevision.revision == revision_number,
                    ConfigurationRevision.status == "published",
                    ConfigurationRevision.content_hash == content_hash,
                    Program.status == "active",
                )
            ).first()

            if row is None:
                return False

            config, published = row

            if (
                not isinstance(published.content, dict)
                or published.content.get("enabled") is not True
            ):
                return False

            approval = _latest_provider_approval(
                session, config, revision_number
            )

            return (
                approval is not None
                and approval.action == "approved"
                and approval.content_hash == published.content_hash
                and (
                    approval.expires_at is None
                    or approval.expires_at > _now()
                )
            )
    except Exception:
        # A database or validation failure must never authorize model execution.
        return False


def _latest_provider_approval(session, config, revision_number):
    from backend.app.models.provider_approval import ProviderApprovalEvent

    return session.scalar(
        select(ProviderApprovalEvent)
        .where(
            ProviderApprovalEvent.institution_id == config.institution_id,
            ProviderApprovalEvent.program_id == config.program_id,
            ProviderApprovalEvent.configuration_id == config.id,
            ProviderApprovalEvent.configuration_revision == revision_number,
        )
        .order_by(
            ProviderApprovalEvent.decision_at.desc(),
            ProviderApprovalEvent.id.desc(),
        )
        .limit(1)
    )


def approve_model_provider(
    session, *, access, actor_id, configuration_id, expected_revision,
    expires_at=None,
):
    from backend.app.models.provider_approval import ProviderApprovalEvent

    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.kind != "model" or config.current_revision != expected_revision:
        raise ValueError("Provider approval requires the exact current model revision.")

    revision = session.scalar(
        select(ConfigurationRevision)
        .where(
            ConfigurationRevision.configuration_id == config.id,
            ConfigurationRevision.revision == expected_revision,
        )
        .with_for_update()
    )

    if (
        revision is None
        or revision.status != "tested"
        or revision.tested_at is None
        or not revision.test_result
        or revision.test_result.get("passed") is not True
    ):
        raise ValueError("The exact model revision must pass testing before approval.")

    _validate_model_profile(revision.content, config.program_id)

    if revision.content.get("enabled") is not True:
        raise ValueError("Only an enabled model profile can receive provider approval.")

    actual_hash = _content_hash(revision.content)
    if revision.content_hash != actual_hash:
        raise ValueError("Model profile content hash verification failed.")

    if expires_at is not None:
        if expires_at.tzinfo is None or expires_at <= _now():
            raise ValueError("Provider approval expiry must be a future timezone-aware time.")

    latest = _latest_provider_approval(session, config, expected_revision)
    if latest is not None and latest.action == "approved":
        if latest.expires_at is None or latest.expires_at > _now():
            raise ValueError("This exact model revision already has active provider approval.")

    event = ProviderApprovalEvent(
        institution_id=config.institution_id,
        program_id=config.program_id,
        configuration_id=config.id,
        configuration_revision=expected_revision,
        content_hash=actual_hash,
        provider=revision.content["provider"],
        deployment=revision.content["deployment"],
        action="approved",
        actor_id=actor_id,
        correlation_id=uuid.uuid4(),
        decision_at=_now(),
        expires_at=expires_at,
    )
    session.add(event)
    session.flush()
    return event


def revoke_model_provider(
    session, *, access, actor_id, configuration_id, expected_revision, reason
):
    from backend.app.models.provider_approval import ProviderApprovalEvent

    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.kind != "model":
        raise ValueError("Provider approval applies only to model configurations.")

    latest = _latest_provider_approval(session, config, expected_revision)
    if (
        latest is None
        or latest.action != "approved"
        or (latest.expires_at is not None and latest.expires_at <= _now())
    ):
        raise ValueError("No active provider approval exists for this revision.")

    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A revocation reason is required.")

    event = ProviderApprovalEvent(
        institution_id=config.institution_id,
        program_id=config.program_id,
        configuration_id=config.id,
        configuration_revision=expected_revision,
        content_hash=latest.content_hash,
        provider=latest.provider,
        deployment=latest.deployment,
        action="revoked",
        actor_id=actor_id,
        reason=reason.strip()[:500],
        correlation_id=uuid.uuid4(),
        decision_at=_now(),
    )
    session.add(event)
    session.flush()
    return event


def resolve_active_outreach_configuration(
    session: Session,
    *,
    institution_id,
    program_id,
    configuration_id=None,
    require_exact_revision: int | None = None,
    require_exact_hash: str | None = None,
):
    """Resolve active published outreach channel, playbooks, and escalation config."""
    from backend.app.services.connector_adapter_service import resolve_secret_reference

    institution = uuid.UUID(str(institution_id))
    program = uuid.UUID(str(program_id))
    query = (
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            (ConfigurationRevision.configuration_id == Configuration.id)
            & (ConfigurationRevision.institution_id == Configuration.institution_id)
            & (ConfigurationRevision.program_id == Configuration.program_id)
            & (ConfigurationRevision.revision == Configuration.published_revision),
        )
        .join(
            Program,
            (Program.id == Configuration.program_id)
            & (Program.institution_id == Configuration.institution_id),
        )
        .where(
            Configuration.institution_id == institution,
            Configuration.program_id == program,
            Configuration.kind == "outreach",
            Configuration.published_revision.is_not(None),
            ConfigurationRevision.status == "published",
            Program.status == "active",
        )
    )
    if configuration_id is not None:
        query = query.where(Configuration.id == uuid.UUID(str(configuration_id)))
    else:
        query = query.order_by(Configuration.updated_at.desc())

    row = session.execute(query.limit(1)).first()
    if row is None:
        return None

    config, revision = row
    if require_exact_revision is not None and revision.revision != require_exact_revision:
        return None
    if require_exact_hash is not None and revision.content_hash != require_exact_hash:
        return None
    if not isinstance(revision.content, dict) or revision.content.get("enabled") is not True:
        return None
    if _content_hash(revision.content) != revision.content_hash:
        return None

    validate_outreach_configuration(revision.content, program)
    credential = resolve_secret_reference(revision.credential_binding, institution)
    return {
        "configuration_id": config.id,
        "revision": revision.revision,
        "content_hash": revision.content_hash,
        "content": revision.content,
        "credential": credential,
    }

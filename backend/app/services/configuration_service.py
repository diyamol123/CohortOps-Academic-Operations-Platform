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
    expected_revision, content, credential_binding=None
):
    _validate_content(content)
    config = _locked_configuration(session, configuration_id)
    _check_access(access, config.institution_id, config.program_id)

    if config.kind == "connector":
        if not isinstance(content, dict):
            raise ValueError("Connector configuration content must be an object.")
        _validate_connector_mappings(content)

    _validate_credential_binding(credential_binding, config.institution_id)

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

        if config.kind == "policy":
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

            _, published = row
            return (
                isinstance(published.content, dict)
                and published.content.get("enabled") is True
            )
    except Exception:
        # A database or validation failure must never authorize model execution.
        return False

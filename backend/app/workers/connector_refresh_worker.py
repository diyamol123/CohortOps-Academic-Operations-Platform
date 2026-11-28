"""Background execution for institution-scoped connector refresh runs."""

import sys
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select

from backend.app.db.session import get_session_factory
from backend.app.models.c02_controls import ConnectorRefreshRun
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.learning_events import Connector
from backend.app.services.c02_control_service import (
    claim_connector_refresh,
    consume_workload_quota,
)
from backend.app.services.connector_adapter_service import (
    ConnectorAdapterError,
    execute_registered_adapter,
)
from backend.app.services.learning_event_service import (
    ingest_learning_event,
)
from backend.app.services.scope_service import (
    resolve_effective_access,
    scope_allows,
)


def _authorize(session, run, connector):
    """Recheck the requester's current authority from database records."""
    access = resolve_effective_access(
        session,
        user_id=run.requested_by,
        institution_id=run.institution_id,
    )

    if connector.program_id is None or not scope_allows(
        access,
        institution_id=run.institution_id,
        program_id=connector.program_id,
        required_roles={"technical_operator"},
    ):
        raise PermissionError("authorization_revoked")


def _published_configuration(session, connector):
    """Find exactly one published configuration for this connector."""
    rows = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            ConfigurationRevision.configuration_id == Configuration.id,
        )
        .where(
            Configuration.institution_id == connector.institution_id,
            Configuration.program_id == connector.program_id,
            Configuration.kind == "connector",
            Configuration.published_revision == ConfigurationRevision.revision,
            ConfigurationRevision.status == "published",
        )
    ).all()

    matches = []
    for config, revision in rows:
        content = revision.content
        if not isinstance(content, dict):
            continue

        configured_connector = content.get("connector_key")
        configured_id = content.get("connector_id")

        if (
            configured_connector == connector.connector_key
            or configured_id == str(connector.id)
        ):
            matches.append((config, revision))

    if len(matches) != 1:
        raise ConnectorAdapterError("published_configuration_unavailable")

    return matches[0]


def _parse_timestamp(value):
    if not isinstance(value, str):
        raise ConnectorAdapterError("invalid_connector_timestamp")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ConnectorAdapterError("invalid_connector_timestamp") from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ConnectorAdapterError("invalid_connector_timestamp")

    return parsed


def _mark_failed(factory, run_id, failure_code):
    with factory.begin() as session:
        run = session.execute(
            select(ConnectorRefreshRun)
            .where(ConnectorRefreshRun.id == run_id)
            .with_for_update()
        ).scalar_one_or_none()

        if run is not None and run.status == "running":
            run.status = "failed"
            run.failure_code = failure_code[:100]
            run.completed_at = datetime.now(timezone.utc)


def run_connector_refresh(run_id: UUID):
    """Execute one queued refresh. Returns a compact, non-sensitive result."""
    factory = get_session_factory()

    # Claim and commit the state transition before external network activity.
    with factory.begin() as session:
        existing = session.execute(
            select(ConnectorRefreshRun)
            .where(ConnectorRefreshRun.id == run_id)
            .with_for_update()
        ).scalar_one_or_none()

        if existing is None:
            raise LookupError("Refresh run not found.")

        if existing.status != "queued":
            return {"id": str(run_id), "status": existing.status}

        run = claim_connector_refresh(session, run_id=run_id)
        if run.status != "running":
            return {
                "id": str(run_id),
                "status": run.status,
                "failure_code": run.failure_code,
            }

    try:
        # Load connector, verify fresh access and locate its exact published
        # configuration. Consume quota before making an external request.
        with factory.begin() as session:
            run = session.get(ConnectorRefreshRun, run_id)
            connector = session.execute(
                select(Connector).where(
                    Connector.id == run.connector_id,
                    Connector.institution_id == run.institution_id,
                    Connector.status == "active",
                )
            ).scalar_one_or_none()

            if connector is None:
                raise ConnectorAdapterError("connector_unavailable")

            _authorize(session, run, connector)
            config, revision = _published_configuration(session, connector)

            consume_workload_quota(
                session,
                institution_id=run.institution_id,
                workload_key="connector_refresh",
                units=1,
            )

            institution_id = run.institution_id
            connector_id = connector.id
            program_id = connector.program_id
            connector_key = connector.connector_key
            content = revision.content
            credential_binding = revision.credential_binding
            configuration_id = config.id
            configuration_revision = revision.revision
            configuration_hash = revision.content_hash

        records, watermark = execute_registered_adapter(
            institution_id=institution_id,
            content=content,
            credential_binding=credential_binding,
        )

        created = 0
        updated = 0

        for record in records:
            # Recheck permission and the exact published configuration before
            # every write. A revoked grant or withdrawn revision stops the run.
            with factory() as session:
                current_run = session.get(ConnectorRefreshRun, run_id)
                current_connector = session.execute(
                    select(Connector).where(
                        Connector.id == connector_id,
                        Connector.institution_id == institution_id,
                        Connector.status == "active",
                    )
                ).scalar_one_or_none()

                if current_run is None or current_run.status != "running":
                    raise ConnectorAdapterError("refresh_run_not_active")

                if current_connector is None:
                    raise ConnectorAdapterError("connector_unavailable")

                _authorize(session, current_run, current_connector)

                current_config = session.execute(
                    select(Configuration, ConfigurationRevision)
                    .join(
                        ConfigurationRevision,
                        ConfigurationRevision.configuration_id == Configuration.id,
                    )
                    .where(
                        Configuration.id == configuration_id,
                        Configuration.institution_id == institution_id,
                        Configuration.program_id == program_id,
                        Configuration.kind == "connector",
                        Configuration.published_revision == configuration_revision,
                        ConfigurationRevision.revision == configuration_revision,
                        ConfigurationRevision.status == "published",
                        ConfigurationRevision.content_hash == configuration_hash,
                    )
                ).first()

                if current_config is None:
                    raise ConnectorAdapterError("configuration_withdrawn")

            enrollment_id = UUID(str(record["enrollment_id"]))
            occurred_at = _parse_timestamp(record["occurred_at"])
            provenance = record.get("provenance", {})
            if not isinstance(provenance, dict):
                raise ConnectorAdapterError("invalid_connector_record")

            # This service owns its transaction; use a fresh session for each
            # event so a partially completed batch remains safely revisioned.
            with factory() as event_session:
                ingest_learning_event(
                    event_session,
                    institution_id=institution_id,
                    program_id=program_id,
                    connector_id=connector_id,
                    enrollment_id=enrollment_id,
                    external_event_id=record["external_event_id"],
                    revision=record["revision"],
                    kind=record["kind"],
                    occurred_at=occurred_at,
                    provenance={
                        **provenance,
                        "connector_key": connector_key,
                        "configuration_revision": configuration_revision,
                    },
                )

            if record["revision"] == 1:
                created += 1
            else:
                updated += 1

            with factory.begin() as session:
                run = session.execute(
                    select(ConnectorRefreshRun)
                    .where(ConnectorRefreshRun.id == run_id)
                    .with_for_update()
                ).scalar_one()

                if run.status != "running":
                    raise ConnectorAdapterError("refresh_run_not_active")

                run.records_seen += 1
                run.records_created += int(record["revision"] == 1)
                run.records_updated += int(record["revision"] > 1)

        with factory.begin() as session:
            run = session.execute(
                select(ConnectorRefreshRun)
                .where(ConnectorRefreshRun.id == run_id)
                .with_for_update()
            ).scalar_one()

            if run.status != "running":
                raise ConnectorAdapterError("refresh_run_not_active")

            run.source_watermark = watermark
            run.status = "succeeded"
            run.failure_code = None
            run.completed_at = datetime.now(timezone.utc)

        return {
            "id": str(run_id),
            "status": "succeeded",
            "records_seen": len(records),
            "records_created": created,
            "records_updated": updated,
        }

    except PermissionError:
        _mark_failed(factory, run_id, "authorization_revoked")
        return {"id": str(run_id), "status": "failed",
                "failure_code": "authorization_revoked"}

    except ConnectorAdapterError as error:
        _mark_failed(factory, run_id, str(error))
        return {"id": str(run_id), "status": "failed",
                "failure_code": str(error)}

    except Exception:
        # Do not expose source payloads, credentials, SQL errors or tracebacks
        # through the refresh-run API.
        _mark_failed(factory, run_id, "connector_execution_failed")
        return {"id": str(run_id), "status": "failed",
                "failure_code": "connector_execution_failed"}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python -m backend.app.workers.connector_refresh_worker RUN_ID"
        )

    result = run_connector_refresh(UUID(sys.argv[1]))
    print(result)

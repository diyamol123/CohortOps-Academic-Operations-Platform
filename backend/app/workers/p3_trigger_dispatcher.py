"""Fail-closed dispatcher for durable P3 trigger outbox records."""

from datetime import datetime, timezone

from sqlalchemy import select

from backend.app.models.p3_trigger_outbox import P3TriggerOutbox
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.provider_approval import ProviderApprovalEvent
from backend.app.services.agent_run_service import (
    AgentRunRevisionConflict,
    AgentRunSubjectNotFound,
    AgentRunTriggerConflict,
    enqueue_agent_run,
)


def dispatch_p3_triggers(session, *, limit=50):
    now = datetime.now(timezone.utc)
    dispatched = 0

    rows = session.execute(
        select(P3TriggerOutbox)
        .where(P3TriggerOutbox.status.in_(["pending", "deferred"]))
        .order_by(P3TriggerOutbox.created_at, P3TriggerOutbox.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars().all()

    for trigger in rows:
        profiles = session.execute(
            select(Configuration, ConfigurationRevision)
            .join(
                ConfigurationRevision,
                (ConfigurationRevision.configuration_id == Configuration.id)
                & (ConfigurationRevision.institution_id == Configuration.institution_id)
                & (ConfigurationRevision.program_id == Configuration.program_id)
                & (ConfigurationRevision.revision == Configuration.published_revision),
            )
            .where(
                Configuration.institution_id == trigger.institution_id,
                Configuration.program_id == trigger.program_id,
                Configuration.kind == "model",
                Configuration.published_revision.is_not(None),
                ConfigurationRevision.status == "published",
            )
        ).all()

        approved = []

        for config, revision in profiles:
            content = revision.content
            if not isinstance(content, dict) or content.get("enabled") is not True:
                continue
            if trigger.capability not in content.get("allowed_capabilities", []):
                continue
            if content.get("program_scope") != str(trigger.program_id):
                continue
            if revision.content_hash is None or len(revision.content_hash) != 64:
                continue

            approval = session.execute(
                select(ProviderApprovalEvent)
                .where(
                    ProviderApprovalEvent.institution_id == trigger.institution_id,
                    ProviderApprovalEvent.program_id == trigger.program_id,
                    ProviderApprovalEvent.configuration_id == config.id,
                    ProviderApprovalEvent.configuration_revision == revision.revision,
                    ProviderApprovalEvent.content_hash == revision.content_hash,
                )
                .order_by(
                    ProviderApprovalEvent.decision_at.desc(),
                    ProviderApprovalEvent.id.desc(),
                )
                .limit(1)
            ).scalar_one_or_none()

            if (
                approval is not None
                and approval.action == "approved"
                and (approval.expires_at is None or approval.expires_at > now)
            ):
                approved.append(config)

        if len(approved) != 1:
            trigger.status = "deferred"
            trigger.defer_reason = (
                "no_approved_model_profile"
                if not approved else "ambiguous_approved_model_profiles"
            )
            continue

        subject_id = (
            trigger.case_id
            if trigger.capability == "learner_case_preparation"
            else trigger.cohort_id
        )
        source_id = (
            trigger.source_event_id
            if trigger.capability == "learner_case_preparation"
            else trigger.source_signal_id
        )

        try:
            with session.begin_nested():
                enqueue_agent_run(
                    session,
                    institution_id=trigger.institution_id,
                    program_id=trigger.program_id,
                    capability=trigger.capability,
                    subject_id=subject_id,
                    expected_revision=trigger.trigger_revision,
                    trigger_reference=str(source_id),
                    configuration_id=approved[0].id,
                )
            trigger.status = "processed"
            trigger.defer_reason = None
            trigger.processed_at = now
            dispatched += 1
        except AgentRunRevisionConflict:
            trigger.status = "failed"
            trigger.defer_reason = "stale_subject_revision"
            trigger.processed_at = now
        except AgentRunSubjectNotFound:
            trigger.status = "failed"
            trigger.defer_reason = "subject_or_scope_unavailable"
            trigger.processed_at = now
        except AgentRunTriggerConflict:
            trigger.status = "failed"
            trigger.defer_reason = "trigger_conflict"
            trigger.processed_at = now

    session.flush()
    return dispatched

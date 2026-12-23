"""Scope-checked, idempotent enqueueing for P3 agent capabilities."""

from contextlib import nullcontext
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort, Program
from backend.app.models.agent_run import AgentRun
from backend.app.models.cases import CaseEvent, SupportCase
from backend.app.models.configuration import Configuration, ConfigurationRevision
from backend.app.models.p5_outcomes import OutcomeWindow
from backend.app.models.signals import Signal


COHORT_INVESTIGATION = "cohort_investigation"
LEARNER_CASE_PREPARATION = "learner_case_preparation"
OUTCOME_REVIEW = "outcome_review"


class AgentRunError(Exception):
    """Base error for P3 agent-run enqueue operations."""


class AgentRunSubjectNotFound(AgentRunError):
    """The requested subject or trigger is not in the supplied scope."""


class AgentRunRevisionConflict(AgentRunError):
    """The requested subject revision is no longer current."""


class AgentRunTriggerConflict(AgentRunError):
    """A durable run key was reused with a different trigger event."""


def _transaction(session: Session):
    """Join a caller transaction, or create one for standalone use."""
    return nullcontext() if session.in_transaction() else session.begin()


def _uuid(value, field_name: str) -> UUID:
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{field_name} must be a valid UUID.") from exc


def _published_model_revision(
    session: Session,
    *,
    configuration_id,
    institution_id: UUID,
    program_id: UUID,
):
    """Return the exact enabled published model revision, or None."""
    if configuration_id is None:
        return None

    try:
        config_id = _uuid(configuration_id, "configuration_id")
    except ValueError:
        return None

    row = session.execute(
        select(Configuration, ConfigurationRevision)
        .join(
            ConfigurationRevision,
            (ConfigurationRevision.configuration_id == Configuration.id)
            & (ConfigurationRevision.institution_id == Configuration.institution_id)
            & (ConfigurationRevision.program_id == Configuration.program_id),
        )
        .join(
            Program,
            (Program.id == Configuration.program_id)
            & (Program.institution_id == Configuration.institution_id),
        )
        .where(
            Configuration.id == config_id,
            Configuration.institution_id == institution_id,
            Configuration.program_id == program_id,
            Configuration.kind == "model",
            Configuration.published_revision == ConfigurationRevision.revision,
            ConfigurationRevision.status == "published",
            Program.status == "active",
        )
        .with_for_update()
    ).first()

    if row is None:
        return None

    config, revision = row
    if not isinstance(revision.content, dict):
        return None
    if revision.content.get("enabled") is not True:
        return None
    if not isinstance(revision.content_hash, str) or len(revision.content_hash) != 64:
        return None

    return config.id, revision.revision, revision.content_hash


def enqueue_agent_run(
    session: Session,
    *,
    institution_id,
    program_id,
    capability: str,
    subject_id,
    expected_revision: int,
    trigger_reference: str,
    configuration_id=None,
) -> AgentRun:
    """Enqueue one revision-bound run, deduplicated by subject and profile.

    No provider is called and no workload quota is consumed here.
    An unavailable or disabled model profile creates a fallback run.
    """
    institution_id = _uuid(institution_id, "institution_id")
    program_id = _uuid(program_id, "program_id")
    subject_id = _uuid(subject_id, "subject_id")

    if capability not in {
        COHORT_INVESTIGATION,
        LEARNER_CASE_PREPARATION,
        OUTCOME_REVIEW,
    }:
        raise ValueError("Unsupported P3 agent capability.")

    if (
        isinstance(expected_revision, bool)
        or not isinstance(expected_revision, int)
        or expected_revision < 1
    ):
        raise ValueError("expected_revision must be a positive integer.")

    if (
        not isinstance(trigger_reference, str)
        or not trigger_reference.strip()
        or len(trigger_reference.strip()) > 200
    ):
        raise ValueError("trigger_reference must contain 1–200 characters.")

    trigger_reference = trigger_reference.strip()

    # Validate trigger identity before opening a database transaction.
    try:
        _uuid(trigger_reference, "trigger_reference")
    except ValueError as exc:
        if capability == COHORT_INVESTIGATION:
            expected_trigger = "signal ID"
        elif capability == LEARNER_CASE_PREPARATION:
            expected_trigger = "case event ID"
        else:
            expected_trigger = "outcome window ID"
        raise AgentRunSubjectNotFound(
            f"This capability requires a valid {expected_trigger} as trigger_reference."
        ) from exc

    with _transaction(session):
        program = session.scalar(
            select(Program).where(
                Program.id == program_id,
                Program.institution_id == institution_id,
                Program.status == "active",
            )
        )
        if program is None:
            raise AgentRunSubjectNotFound(
                "Program not found or inactive in the requested institution."
            )

        cohort_id = None
        case_id = None

        if capability == COHORT_INVESTIGATION:
            cohort = session.scalar(
                select(Cohort)
                .where(
                    Cohort.id == subject_id,
                    Cohort.institution_id == institution_id,
                    Cohort.program_id == program_id,
                )
                .with_for_update()
            )
            if cohort is None:
                raise AgentRunSubjectNotFound(
                    "Cohort not found in the requested scope."
                )
            if cohort.revision != expected_revision:
                raise AgentRunRevisionConflict("Cohort revision has changed.")

            signal_id = _uuid(trigger_reference, "trigger_reference")

            signal = session.scalar(
                select(Signal).where(
                    Signal.id == signal_id,
                    Signal.institution_id == institution_id,
                    Signal.program_id == program_id,
                    Signal.cohort_id == subject_id,
                    Signal.enrollment_id.is_(None),
                )
            )
            if signal is None:
                raise AgentRunSubjectNotFound(
                    "Trigger signal does not belong to this cohort and scope."
                )
            cohort_id = cohort.id

        elif capability == LEARNER_CASE_PREPARATION:
            case = session.scalar(
                select(SupportCase)
                .where(
                    SupportCase.id == subject_id,
                    SupportCase.institution_id == institution_id,
                    SupportCase.program_id == program_id,
                )
                .with_for_update()
            )
            if case is None:
                raise AgentRunSubjectNotFound(
                    "Support case not found in the requested scope."
                )
            if case.revision != expected_revision:
                raise AgentRunRevisionConflict(
                    "Support case revision has changed."
                )
            case_event_id = _uuid(trigger_reference, "trigger_reference")
            case_event = session.scalar(
                select(CaseEvent).where(
                    CaseEvent.id == case_event_id,
                    CaseEvent.institution_id == institution_id,
                    CaseEvent.program_id == program_id,
                    CaseEvent.case_id == case.id,
                    CaseEvent.revision == expected_revision,
                )
            )
            if case_event is None:
                raise AgentRunSubjectNotFound(
                    "Trigger case event does not belong to this case, scope, and revision."
                )
            case_id = case.id

        else:
            window_id = _uuid(trigger_reference, "trigger_reference")
            if window_id != subject_id:
                raise AgentRunSubjectNotFound(
                    "Outcome review subject_id and trigger_reference must match the outcome window ID."
                )
            window = session.scalar(
                select(OutcomeWindow)
                .where(
                    OutcomeWindow.id == window_id,
                    OutcomeWindow.institution_id == institution_id,
                    OutcomeWindow.program_id == program_id,
                )
                .with_for_update()
            )
            if window is None:
                raise AgentRunSubjectNotFound(
                    "Outcome window not found in the requested scope."
                )
            if window.revision != expected_revision:
                raise AgentRunRevisionConflict(
                    "Outcome window revision has changed."
                )
            if window.status not in {"closed", "reviewed"}:
                raise AgentRunRevisionConflict(
                    "Outcome window must be closed before triggering Outcome Review."
                )
            cohort_id = window.cohort_id

        published = _published_model_revision(
            session,
            configuration_id=configuration_id,
            institution_id=institution_id,
            program_id=program_id,
        )

        if published is None:
            config_values = {
                "configuration_id": None,
                "configuration_revision": None,
                "configuration_hash": None,
            }
            status = "fallback"
            failure_code = "model_profile_unavailable"
        else:
            config_id, config_revision, config_hash = published
            config_values = {
                "configuration_id": config_id,
                "configuration_revision": config_revision,
                "configuration_hash": config_hash,
            }
            status = "queued"
            failure_code = None

        values = {
            "institution_id": institution_id,
            "program_id": program_id,
            "capability": capability,
            "cohort_id": cohort_id,
            "case_id": case_id,
            "trigger_revision": expected_revision,
            "trigger_reference": trigger_reference,
            **config_values,
            "status": status,
            "failure_code": failure_code,
        }

        inserted_id = session.execute(
            pg_insert(AgentRun)
            .values(**values)
            .on_conflict_do_nothing()
            .returning(AgentRun.id)
        ).scalar_one_or_none()

        if inserted_id is not None:
            return session.scalar(
                select(AgentRun).where(AgentRun.id == inserted_id)
            )

        existing_query = select(AgentRun).where(
            AgentRun.institution_id == institution_id,
            AgentRun.program_id == program_id,
            AgentRun.capability == capability,
            AgentRun.trigger_revision == expected_revision,
        )

        if capability == OUTCOME_REVIEW:
            existing_query = existing_query.where(
                AgentRun.trigger_reference == trigger_reference
            )
        elif cohort_id is not None:
            existing_query = existing_query.where(
                AgentRun.cohort_id == cohort_id
            )
        else:
            existing_query = existing_query.where(
                AgentRun.case_id == case_id
            )

        if config_values["configuration_id"] is None:
            existing_query = existing_query.where(
                AgentRun.configuration_id.is_(None)
            )
        else:
            existing_query = existing_query.where(
                AgentRun.configuration_id == config_values["configuration_id"],
                AgentRun.configuration_revision == config_values["configuration_revision"],
            )

        existing = session.scalar(
            existing_query.order_by(AgentRun.queued_at).limit(1)
        )
        if existing is None:
            raise AgentRunError(
                "Deduplication conflict occurred but the existing run could not be retrieved."
            )

        if existing.trigger_reference != trigger_reference:
            raise AgentRunTriggerConflict(
                "This subject revision and configuration already have a run "
                "for a different trigger reference."
            )

        return existing

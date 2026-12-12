"""Transactional ingestion of revisioned, institution-scoped learning events."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.app.models.learning_events import (
    Connector,
    LearningEvent,
    LearningEventRevision,
)
from backend.app.models.learners import Enrollment


class LearningEventRevisionConflict(Exception):
    """Raised when an incoming event revision is not the next revision."""

    def __init__(self, expected: int, received: int):
        self.expected = expected
        self.received = received
        super().__init__(
            f"Expected revision {expected}, received revision {received}."
        )


class LearningEventSourceConflict(Exception):
    """Raised when an existing source event is linked to different records."""


def normalize_attendance_rate(value):
    """Validate an explicitly sourced attendance percentage."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("Attendance rate must be a numeric percentage.")
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("Attendance rate must be a numeric percentage.") from None
    if not rate.is_finite() or rate < 0 or rate > 100:
        raise ValueError("Attendance rate must be between 0 and 100.")
    if rate != rate.quantize(Decimal("0.01")):
        raise ValueError("Attendance rate supports at most two decimal places.")
    return rate


def normalize_missed_submissions(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Missed submissions must be a whole number.")
    if value < 0 or value > 1000:
        raise ValueError("Missed submissions must be between 0 and 1000.")
    return value


def ingest_learning_event(
    session: Session,
    *,
    institution_id: UUID,
    program_id: UUID,
    connector_id: UUID,
    enrollment_id: UUID,
    external_event_id: str,
    revision: int,
    kind: str,
    occurred_at: datetime,
    provenance: dict,
    attendance_rate=None,
    missed_submissions=None,
    return_status: bool = False,
) -> LearningEventRevision | tuple[LearningEventRevision, bool]:
    """
    Insert the next revision of a source event.

    The caller must provide a fresh SQLAlchemy session with no active
    transaction. This function owns and commits its transaction.
    """

    if revision < 1:
        raise ValueError("Revision must be greater than zero.")

    if not external_event_id or not external_event_id.strip():
        raise ValueError("External event ID cannot be empty.")

    if not kind or not kind.strip():
        raise ValueError("Event kind cannot be empty.")

    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise ValueError("Occurred-at timestamp must include a timezone.")

    if not isinstance(provenance, dict):
        raise ValueError("Provenance must be a dictionary.")

    attendance_rate = normalize_attendance_rate(attendance_rate)
    missed_submissions = normalize_missed_submissions(missed_submissions)
    received_at = datetime.now(timezone.utc)

    with session.begin():
        # Confirm that the connector belongs to this institution and
        # is permitted to send events for this program.
        connector = session.execute(
            select(Connector).where(
                Connector.id == connector_id,
                Connector.institution_id == institution_id,
            )
        ).scalar_one_or_none()

        if connector is None:
            raise LearningEventSourceConflict(
                "Connector does not belong to this institution."
            )

        if connector.status != "active":
            raise LearningEventSourceConflict(
                "Connector is not active."
            )

        if connector.program_id not in (None, program_id):
            raise LearningEventSourceConflict(
                "Connector is not authorized for this program."
            )

        # Confirm the enrollment is within the supplied institution
        # and program scope.
        enrollment = session.execute(
            select(Enrollment).where(
                Enrollment.id == enrollment_id,
                Enrollment.institution_id == institution_id,
                Enrollment.program_id == program_id,
            )
        ).scalar_one_or_none()

        if enrollment is None:
            raise LearningEventSourceConflict(
                "Enrollment does not belong to this institution and program."
            )

        # Create the stable source-event identity if it does not exist.
        # PostgreSQL handles simultaneous first-time inserts safely.
        session.execute(
            pg_insert(LearningEvent)
            .values(
                institution_id=institution_id,
                program_id=program_id,
                connector_id=connector_id,
                enrollment_id=enrollment_id,
                external_event_id=external_event_id,
                latest_revision=None,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    LearningEvent.institution_id,
                    LearningEvent.connector_id,
                    LearningEvent.external_event_id,
                ]
            )
        )

        # Lock the event identity so concurrent requests cannot both
        # accept the same next revision.
        event = session.execute(
            select(LearningEvent)
            .where(
                LearningEvent.institution_id == institution_id,
                LearningEvent.connector_id == connector_id,
                LearningEvent.external_event_id == external_event_id,
            )
            .with_for_update()
        ).scalar_one()

        # A source event must remain associated with its original
        # program and enrollment.
        if (
            event.program_id != program_id
            or event.enrollment_id != enrollment_id
        ):
            raise LearningEventSourceConflict(
                "Source event is already associated with another enrollment."
            )

        expected_revision = (event.latest_revision or 0) + 1

        # Return an existing revision for an identical source replay.
        if revision <= (event.latest_revision or 0):
            existing_revision = session.execute(
                select(LearningEventRevision).where(
                    LearningEventRevision.institution_id == institution_id,
                    LearningEventRevision.learning_event_id == event.id,
                    LearningEventRevision.revision == revision,
                )
            ).scalar_one_or_none()

            ignored_metadata = {
                "connector_key",
                "configuration_revision",
            }
            incoming_source = {
                key: value
                for key, value in provenance.items()
                if key not in ignored_metadata
            }
            stored_source = {
                key: value
                for key, value in (existing_revision.provenance or {}).items()
                if key not in ignored_metadata
            } if existing_revision is not None else {}

            if (
                existing_revision is not None
                and existing_revision.kind == kind
                and existing_revision.attendance_rate == attendance_rate
                and existing_revision.missed_submissions == missed_submissions
                and existing_revision.occurred_at.astimezone(timezone.utc)
                    == occurred_at.astimezone(timezone.utc)
                and stored_source == incoming_source
            ):
                if return_status:
                    return existing_revision, False
                return existing_revision

            raise LearningEventRevisionConflict(
                expected=expected_revision,
                received=revision,
            )

        if revision != expected_revision:
            raise LearningEventRevisionConflict(
                expected=expected_revision,
                received=revision,
            )

        revision_record = LearningEventRevision(
            institution_id=institution_id,
            learning_event_id=event.id,
            revision=revision,
            kind=kind,
            occurred_at=occurred_at,
            received_at=received_at,
            provenance=provenance,
            attendance_rate=attendance_rate,
            missed_submissions=missed_submissions,
        )

        session.add(revision_record)
        event.latest_revision = revision

        # Force constraint checks before leaving the transaction.
        session.flush()

    if return_status:
        return revision_record, True
    return revision_record

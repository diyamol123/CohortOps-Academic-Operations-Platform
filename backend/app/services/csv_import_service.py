"""Deterministic CSV preview validation for learner imports."""

import csv
import io
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.academic import Cohort, Program
from backend.app.models.learning_events import Connector


REQUIRED_COLUMNS = {
    "external_entity_key",
    "learner_status",
    "program_id",
    "cohort_id",
    "enrollment_status",
    "start_at",
}

ALLOWED_LEARNER_STATUSES = {"active", "inactive"}
ALLOWED_ENROLLMENT_STATUSES = {"active", "completed", "withdrawn"}


class CSVImportValidationError(ValueError):
    pass


def preview_learner_csv(
    session: Session,
    *,
    institution_id: UUID,
    connector_key: str,
    csv_content: str,
) -> dict:
    """Validate CSV rows without creating or changing database records."""

    if not connector_key or len(connector_key) > 100:
        raise CSVImportValidationError("Invalid connector key.")

    connector = session.execute(
        select(Connector).where(
            Connector.institution_id == institution_id,
            Connector.connector_key == connector_key,
            Connector.status == "active",
        )
    ).scalar_one_or_none()

    if connector is None:
        raise CSVImportValidationError(
            "An active connector with this key was not found in the institution."
        )

    try:
        reader = csv.DictReader(io.StringIO(csv_content))
    except (csv.Error, UnicodeError) as exc:
        raise CSVImportValidationError("Unable to read CSV content.") from exc

    if not reader.fieldnames:
        raise CSVImportValidationError("CSV header row is required.")

    headers = [header.strip() for header in reader.fieldnames if header]
    if len(headers) != len(set(headers)):
        raise CSVImportValidationError("Duplicate CSV headers.")

    missing = sorted(REQUIRED_COLUMNS - set(headers))
    if missing:
        raise CSVImportValidationError(
            "Missing required columns: " + ", ".join(missing)
        )

    rows = []
    errors = []
    seen_external_keys = set()

    for row_number, raw in enumerate(reader, start=2):
        row = {
            (key or "").strip(): (value or "").strip()
            for key, value in raw.items()
            if key is not None
        }

        row_errors = []

        external_key = row.get("external_entity_key", "")
        if not external_key:
            row_errors.append("external_entity_key is required.")
        elif len(external_key) > 200:
            row_errors.append("external_entity_key exceeds 200 characters.")
        elif external_key in seen_external_keys:
            row_errors.append("Duplicate external_entity_key in this CSV.")
        else:
            seen_external_keys.add(external_key)

        learner_status = row.get("learner_status", "active") or "active"
        if learner_status not in ALLOWED_LEARNER_STATUSES:
            row_errors.append("Invalid learner_status.")

        enrollment_status = row.get("enrollment_status", "active") or "active"
        if enrollment_status not in ALLOWED_ENROLLMENT_STATUSES:
            row_errors.append("Invalid enrollment_status.")

        try:
            program_id = UUID(row.get("program_id", ""))
        except (ValueError, TypeError):
            program_id = None
            row_errors.append("program_id must be a valid UUID.")

        try:
            cohort_id = UUID(row.get("cohort_id", ""))
        except (ValueError, TypeError):
            cohort_id = None
            row_errors.append("cohort_id must be a valid UUID.")

        start_at = row.get("start_at", "")
        if not start_at:
            row_errors.append("start_at is required.")
        else:
            from datetime import datetime

            try:
                parsed_start = datetime.fromisoformat(
                    start_at.replace("Z", "+00:00")
                )
                if parsed_start.tzinfo is None:
                    row_errors.append("start_at must include a timezone.")
            except ValueError:
                row_errors.append("start_at must be an ISO-8601 datetime.")

        if (
            connector is not None
            and connector.program_id is not None
            and program_id is not None
            and connector.program_id != program_id
        ):
            row_errors.append(
                "The row program does not match the connector program."
            )

        if program_id and cohort_id:
            cohort = session.execute(
                select(Cohort).join(
                    Program,
                    (Program.id == Cohort.program_id)
                    & (Program.institution_id == Cohort.institution_id),
                ).where(
                    Cohort.id == cohort_id,
                    Cohort.program_id == program_id,
                    Cohort.institution_id == institution_id,
                    Program.institution_id == institution_id,
                )
            ).scalar_one_or_none()

            if cohort is None:
                row_errors.append(
                    "Program/cohort does not belong to this institution."
                )

        item = {
            "row_number": row_number,
            "external_entity_key": external_key,
            "learner_status": learner_status,
            "program_id": str(program_id) if program_id else None,
            "cohort_id": str(cohort_id) if cohort_id else None,
            "enrollment_status": enrollment_status,
            "start_at": start_at,
            "valid": not row_errors,
            "errors": row_errors,
        }
        rows.append(item)

        if row_errors:
            errors.append({
                "row_number": row_number,
                "errors": row_errors,
            })

    return {
        "total_rows": len(rows),
        "valid_rows": sum(1 for row in rows if row["valid"]),
        "invalid_rows": len(errors),
        "rows": rows,
        "errors": errors,
        "preview_only": True,
    }


def import_learner_rows(
    session: Session,
    *,
    institution_id: UUID,
    connector_key: str,
    rows: list[dict],
) -> dict:
    """Persist valid rows using source aliases for repeat-safe identity."""
    from datetime import datetime
    from backend.app.models.learners import (
        Enrollment,
        Learner,
        LearnerSourceAlias,
    )

    # Lock this connector so concurrent imports through it are serialized.
    connector = session.execute(
        select(Connector)
        .where(
            Connector.institution_id == institution_id,
            Connector.connector_key == connector_key,
            Connector.status == "active",
        )
        .with_for_update()
    ).scalar_one_or_none()

    if connector is None:
        raise CSVImportValidationError(
            "The active connector is no longer available."
        )

    created_learners = 0
    created_enrollments = 0
    unchanged_rows = 0
    imported_rows = []
    valid_rows = [row for row in rows if row["valid"]]

    for row in valid_rows:
        external_key = row["external_entity_key"]

        alias = session.execute(
            select(LearnerSourceAlias).where(
                LearnerSourceAlias.institution_id == institution_id,
                LearnerSourceAlias.connector_key == connector_key,
                LearnerSourceAlias.external_entity_key == external_key,
            )
        ).scalar_one_or_none()

        learner_created = False

        if alias is None:
            learner = Learner(
                institution_id=institution_id,
                status=row["learner_status"],
            )
            session.add(learner)
            session.flush()

            alias = LearnerSourceAlias(
                institution_id=institution_id,
                learner_id=learner.id,
                connector_key=connector_key,
                external_entity_key=external_key,
            )
            session.add(alias)
            session.flush()
            created_learners += 1
            learner_created = True
        else:
            learner = session.execute(
                select(Learner).where(
                    Learner.id == alias.learner_id,
                    Learner.institution_id == institution_id,
                )
            ).scalar_one()

        program_id = UUID(row["program_id"])
        cohort_id = UUID(row["cohort_id"])

        enrollment = session.execute(
            select(Enrollment).where(
                Enrollment.institution_id == institution_id,
                Enrollment.learner_id == learner.id,
                Enrollment.program_id == program_id,
                Enrollment.cohort_id == cohort_id,
            )
        ).scalar_one_or_none()

        if enrollment is None:
            start_at = datetime.fromisoformat(
                row["start_at"].replace("Z", "+00:00")
            )
            enrollment = Enrollment(
                institution_id=institution_id,
                learner_id=learner.id,
                program_id=program_id,
                cohort_id=cohort_id,
                status=row["enrollment_status"],
                start_at=start_at,
                revision=1,
            )
            session.add(enrollment)
            session.flush()
            created_enrollments += 1
            row_status = "imported"
        else:
            unchanged_rows += 1
            row_status = "unchanged"

        imported_rows.append({
            "row_number": row["row_number"],
            "external_entity_key": external_key,
            "learner_id": str(learner.id),
            "enrollment_id": str(enrollment.id),
            "learner_created": learner_created,
            "status": row_status,
        })

    return {
        "total_rows": len(rows),
        "valid_rows": len(valid_rows),
        "invalid_rows": len(rows) - len(valid_rows),
        "created_learners": created_learners,
        "created_enrollments": created_enrollments,
        "unchanged_rows": unchanged_rows,
        "imported_rows": imported_rows,
        "errors": [
            {"row_number": row["row_number"], "errors": row["errors"]}
            for row in rows if not row["valid"]
        ],
        "preview_only": False,
    }

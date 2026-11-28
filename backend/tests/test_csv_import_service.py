"""Tests for deterministic learner CSV preview validation."""

from uuid import uuid4

import pytest

from backend.app.db.session import get_session_factory
from backend.app.models.academic import Institution, Program, Cohort
from backend.app.models.learning_events import Connector
from backend.app.services.csv_import_service import (
    CSVImportValidationError,
    preview_learner_csv,
)


@pytest.fixture
def csv_context():
    factory = get_session_factory()
    institution_id = uuid4()
    program_id = uuid4()
    cohort_id = uuid4()
    connector_key = f"csv-test-{uuid4().hex[:8]}"

    with factory.begin() as session:
        session.add(Institution(
            id=institution_id,
            name="CSV Test Institution",
            code=f"CSV-{uuid4().hex[:8]}",
        ))
        session.flush()

        session.add(Program(
            id=program_id,
            institution_id=institution_id,
            name="CSV Test Program",
            code=f"CP-{uuid4().hex[:8]}",
        ))
        session.flush()

        session.add(Cohort(
            id=cohort_id,
            institution_id=institution_id,
            program_id=program_id,
            name="CSV Test Cohort",
            academic_year="2026-2027",
            code=f"CC-{uuid4().hex[:8]}",
        ))

        session.add(Connector(
            institution_id=institution_id,
            program_id=program_id,
            connector_key=connector_key,
            name="CSV Test Connector",
            status="active",
        ))

    yield factory, institution_id, program_id, cohort_id, connector_key

    with factory.begin() as session:
        session.query(Connector).filter_by(
            institution_id=institution_id
        ).delete()
        session.query(Cohort).filter_by(
            institution_id=institution_id
        ).delete()
        session.query(Program).filter_by(
            institution_id=institution_id
        ).delete()
        session.query(Institution).filter_by(
            id=institution_id
        ).delete()


def test_preview_validates_rows_without_writing(csv_context):
    factory, institution_id, program_id, cohort_id, connector_key = csv_context

    csv_content = (
        "external_entity_key,learner_status,program_id,cohort_id,"
        "enrollment_status,start_at\n"
        f"EXT-001,active,{program_id},{cohort_id},active,"
        "2026-11-25T10:00:00+00:00\n"
    )

    with factory() as session:
        result = preview_learner_csv(
            session,
            institution_id=institution_id,
            connector_key=connector_key,
            csv_content=csv_content,
        )

        assert result["total_rows"] == 1
        assert result["valid_rows"] == 1
        assert result["invalid_rows"] == 0
        assert result["preview_only"] is True


def test_preview_rejects_unknown_connector(csv_context):
    factory, institution_id, _, _, _ = csv_context

    with factory() as session:
        with pytest.raises(CSVImportValidationError):
            preview_learner_csv(
                session,
                institution_id=institution_id,
                connector_key="missing-connector",
                csv_content="external_entity_key\nEXT-001\n",
            )


def test_preview_rejects_missing_columns(csv_context):
    factory, institution_id, _, _, connector_key = csv_context

    with factory() as session:
        with pytest.raises(CSVImportValidationError, match="Missing required"):
            preview_learner_csv(
                session,
                institution_id=institution_id,
                connector_key=connector_key,
                csv_content="external_entity_key,learner_status\nEXT-001,active\n",
            )

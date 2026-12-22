import uuid

import pytest

from backend.app.services.configuration_service import (
    _validate_credential_binding,
)


@pytest.fixture
def institution_id():
    return uuid.uuid4()


def test_none_secret_reference_is_accepted(institution_id):
    _validate_credential_binding(None, institution_id)


def test_valid_institution_bound_secret_reference_is_accepted(institution_id):
    reference = f"secret-ref:{institution_id}:provider_key-01"
    _validate_credential_binding(reference, institution_id)


@pytest.mark.parametrize(
    "reference",
    [
        "",
        " ",
        "test-binding",
        "secret-ref:",
        "secret-ref:test-binding",
        "secret-ref:institution/model-provider",
        "secret-ref:provider.key_01",
        " secret-ref:00000000-0000-0000-0000-000000000000:key",
        "secret-ref:00000000-0000-0000-0000-000000000000:two words",
        "secret-ref:00000000-0000-0000-0000-000000000000:provider.key",
        "secret-ref:00000000-0000-0000-0000-000000000000:" + ("x" * 81),
    ],
)
def test_invalid_secret_reference_is_rejected(reference, institution_id):
    with pytest.raises(ValueError):
        _validate_credential_binding(reference, institution_id)


def test_secret_reference_for_another_institution_is_rejected(institution_id):
    other_institution = uuid.uuid4()
    reference = f"secret-ref:{other_institution}:provider_key"

    with pytest.raises(ValueError, match="belong to the configuration institution"):
        _validate_credential_binding(reference, institution_id)


def _valid_disabled_model_profile(program_id):
    return {
        "provider": "provider-placeholder",
        "deployment": "deployment-placeholder",
        "enabled": False,
        "allowed_capabilities": [
            "cohort_investigation",
            "learner_case_preparation",
        ],
        "program_scope": str(program_id),
        "data_categories": [
            "cohort_metrics",
            "cohort_membership",
            "activity_timeline",
            "redacted_notes",
            "case_history",
            "intervention_outcomes",
        ],
        "timeout_seconds": 15,
        "max_tool_calls": 3,
        "max_context_items": 50,
    }


def test_disabled_p3_model_profile_is_accepted(institution_id):
    from backend.app.services.configuration_service import _validate_model_profile

    program_id = uuid.uuid4()
    _validate_model_profile(_valid_disabled_model_profile(program_id), program_id)


def test_enabled_model_profile_is_accepted_by_schema(institution_id):
    from backend.app.services.configuration_service import _validate_model_profile

    program_id = uuid.uuid4()
    content = _valid_disabled_model_profile(program_id)
    content["enabled"] = True

    _validate_model_profile(content, program_id)


def test_model_profile_wrong_program_scope_is_rejected(institution_id):
    from backend.app.services.configuration_service import _validate_model_profile

    program_id = uuid.uuid4()
    content = _valid_disabled_model_profile(program_id)
    content["program_scope"] = str(uuid.uuid4())

    with pytest.raises(ValueError, match="program scope"):
        _validate_model_profile(content, program_id)


@pytest.mark.parametrize(
    "field,value",
    [
        ("allowed_capabilities", ["p4_intervention_planning"]),
        ("allowed_capabilities", ["cohort_investigation", "cohort_investigation"]),
        ("data_categories", ["billing_records"]),
        ("data_categories", ["redacted_notes", "redacted_notes"]),
        ("timeout_seconds", 0),
        ("timeout_seconds", 31),
        ("max_tool_calls", 6),
        ("max_context_items", 101),
        ("max_tool_calls", True),
    ],
)
def test_invalid_model_profile_fields_are_rejected(institution_id, field, value):
    from backend.app.services.configuration_service import _validate_model_profile

    program_id = uuid.uuid4()
    content = _valid_disabled_model_profile(program_id)
    content[field] = value

    with pytest.raises(ValueError):
        _validate_model_profile(content, program_id)


def test_model_profile_unknown_fields_are_rejected(institution_id):
    from backend.app.services.configuration_service import _validate_model_profile

    program_id = uuid.uuid4()
    content = _valid_disabled_model_profile(program_id)
    content["arbitrary_tool"] = "unreviewed"

    with pytest.raises(ValueError, match="supported schema"):
        _validate_model_profile(content, program_id)

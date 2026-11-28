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

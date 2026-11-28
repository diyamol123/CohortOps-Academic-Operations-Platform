"""Unit tests for provider-neutral OIDC token verification."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.exceptions import InvalidTokenError

from backend.app.security import oidc


ISSUER = "https://identity.example.test"
AUDIENCE = "cohortops-api"
JWKS_URL = "https://identity.example.test/.well-known/jwks.json"


@pytest.fixture
def signing_keys():
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    return private_key, private_key.public_key()


@pytest.fixture
def configured_oidc(monkeypatch, signing_keys):
    private_key, public_key = signing_keys

    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.setenv("OIDC_JWKS_URL", JWKS_URL)

    class FakeJWKSClient:
        def get_signing_key_from_jwt(self, token):
            return SimpleNamespace(key=public_key)

    monkeypatch.setattr(
        oidc,
        "_get_jwks_client",
        lambda url: FakeJWKSClient(),
    )

    return private_key


def make_token(private_key, **overrides):
    now = datetime.now(timezone.utc)

    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "test-user-001",
        "iat": now,
        "exp": now + timedelta(minutes=10),
    }
    claims.update(overrides)

    return jwt.encode(
        claims,
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )


def test_valid_oidc_token_is_verified(configured_oidc):
    token = make_token(configured_oidc)

    claims = oidc.verify_oidc_token(token)

    assert claims["iss"] == ISSUER
    assert claims["aud"] == AUDIENCE
    assert claims["sub"] == "test-user-001"


def test_wrong_audience_is_rejected(configured_oidc):
    token = make_token(configured_oidc, aud="another-api")

    with pytest.raises(InvalidTokenError):
        oidc.verify_oidc_token(token)


def test_wrong_issuer_is_rejected(configured_oidc):
    token = make_token(
        configured_oidc,
        iss="https://untrusted.example.test",
    )

    with pytest.raises(InvalidTokenError):
        oidc.verify_oidc_token(token)


def test_expired_token_is_rejected(configured_oidc):
    expired = datetime.now(timezone.utc) - timedelta(minutes=5)
    issued = expired - timedelta(minutes=5)

    token = make_token(
        configured_oidc,
        iat=issued,
        exp=expired,
    )

    with pytest.raises(InvalidTokenError):
        oidc.verify_oidc_token(token)


def test_missing_oidc_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    monkeypatch.delenv("OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("OIDC_JWKS_URL", raising=False)

    with pytest.raises(oidc.OIDCConfigurationError):
        oidc.verify_oidc_token("not-a-real-token")


class FakeIdentityResult:
    def __init__(self, identity):
        self.identity = identity

    def scalar_one_or_none(self):
        return self.identity


class FakeIdentitySession:
    def __init__(self, identity):
        self.identity = identity

    def execute(self, statement):
        return FakeIdentityResult(self.identity)


def test_active_database_identity_is_authenticated(monkeypatch):
    from uuid import uuid4
    from fastapi.security import HTTPAuthorizationCredentials

    user_id = uuid4()
    identity = SimpleNamespace(
        id=user_id,
        issuer=ISSUER,
        subject="test-user-001",
        status="active",
    )

    monkeypatch.setattr(
        oidc,
        "verify_oidc_token",
        lambda token: {"iss": ISSUER, "sub": "test-user-001"},
    )

    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="verified-test-token",
    )

    principal = oidc.get_current_user(
        credentials,
        FakeIdentitySession(identity),
    )

    assert principal.user_id == user_id
    assert principal.issuer == ISSUER
    assert principal.subject == "test-user-001"


def test_disabled_database_identity_is_rejected(monkeypatch):
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials

    identity = SimpleNamespace(
        id="disabled-user",
        issuer=ISSUER,
        subject="test-user-001",
        status="disabled",
    )

    monkeypatch.setattr(
        oidc,
        "verify_oidc_token",
        lambda token: {"iss": ISSUER, "sub": "test-user-001"},
    )

    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="verified-test-token",
    )

    with pytest.raises(HTTPException) as error:
        oidc.get_current_user(
            credentials,
            FakeIdentitySession(identity),
        )

    assert error.value.status_code == 403


def test_unprovisioned_database_identity_is_rejected(monkeypatch):
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials

    monkeypatch.setattr(
        oidc,
        "verify_oidc_token",
        lambda token: {"iss": ISSUER, "sub": "unknown-user"},
    )

    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="verified-test-token",
    )

    with pytest.raises(HTTPException) as error:
        oidc.get_current_user(
            credentials,
            FakeIdentitySession(None),
        )

    assert error.value.status_code == 403


def test_missing_bearer_token_is_rejected():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        oidc.get_current_user(
            None,
            FakeIdentitySession(None),
        )

    assert error.value.status_code == 401


def test_oidc_group_claims_cannot_escalate_local_permissions(monkeypatch):
    """Provider group claims must never become local authorization grants."""
    from uuid import uuid4
    from fastapi.security import HTTPAuthorizationCredentials

    user_id = uuid4()
    identity = SimpleNamespace(
        id=user_id,
        issuer=ISSUER,
        subject="test-user-001",
        status="active",
    )

    monkeypatch.setattr(
        oidc,
        "verify_oidc_token",
        lambda token: {
            "iss": ISSUER,
            "sub": "test-user-001",
            "groups": [
                "access_administrator",
                "configuration_administrator",
                "academic_operations_manager",
            ],
            "roles": ["access_administrator"],
        },
    )

    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="verified-test-token",
    )

    principal = oidc.get_current_user(
        credentials,
        FakeIdentitySession(identity),
    )

    assert principal.user_id == user_id
    assert principal.issuer == ISSUER
    assert principal.subject == "test-user-001"

    # Group and role claims are deliberately not part of the principal.
    assert not hasattr(principal, "groups")
    assert not hasattr(principal, "roles")

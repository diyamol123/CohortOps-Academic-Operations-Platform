"""Provider-neutral OIDC access-token verification and identity resolution."""

import os
from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

import jwt
from jwt import PyJWKClient
from jwt.exceptions import (
    InvalidTokenError,
    PyJWKClientConnectionError,
    PyJWKClientError,
)
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.models.access import UserIdentity


ALLOWED_ALGORITHMS = ["RS256", "ES256"]

bearer_scheme = HTTPBearer(auto_error=False)

_request_idp_groups: ContextVar[tuple[str, ...]] = ContextVar(
    "_request_idp_groups", default=()
)


def set_request_idp_groups(groups: tuple[str, ...]) -> Token:
    """Bind verified request-scoped IdP groups for the active ASGI request."""
    return _request_idp_groups.set(groups)


def reset_request_idp_groups(token: Token) -> None:
    """Restore previous request-scoped IdP groups context cleanly."""
    _request_idp_groups.reset(token)


def get_bound_idp_groups() -> tuple[str, ...]:
    """Return verified IdP groups bound to the current HTTP request, if any."""
    return _request_idp_groups.get()


class OIDCConfigurationError(RuntimeError):
    """Raised when required OIDC configuration is missing."""


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """A verified external identity mapped to an active local identity."""

    user_id: UUID
    issuer: str
    subject: str


def _required_setting(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise OIDCConfigurationError(
            f"Required OIDC setting is missing: {name}"
        )
    return value


@lru_cache(maxsize=8)
def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True)


def verify_oidc_token(token: str) -> dict:
    """Verify signature, algorithm, issuer, audience, and required claims."""

    issuer = _required_setting("OIDC_ISSUER")
    audience = _required_setting("OIDC_AUDIENCE")
    jwks_url = _required_setting("OIDC_JWKS_URL")

    signing_key = _get_jwks_client(
        jwks_url
    ).get_signing_key_from_jwt(token)

    claims = jwt.decode(
        token,
        signing_key.key,
        algorithms=ALLOWED_ALGORITHMS,
        issuer=issuer,
        audience=audience,
        options={
            "require": ["exp", "iat", "sub", "iss", "aud"],
        },
    )

    if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
        raise InvalidTokenError("Token subject is missing or invalid.")

    return claims


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_db),
) -> AuthenticatedPrincipal:
    """Authenticate a bearer token and resolve its active local identity."""

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Bearer access token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = verify_oidc_token(credentials.credentials)
    except OIDCConfigurationError:
        raise HTTPException(
            status_code=503,
            detail="Authentication service is not configured.",
        )
    except PyJWKClientConnectionError:
        raise HTTPException(
            status_code=503,
            detail="Identity provider signing keys are temporarily unavailable.",
        )
    except (InvalidTokenError, PyJWKClientError):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    identity = session.execute(
        select(UserIdentity).where(
            UserIdentity.issuer == claims["iss"],
            UserIdentity.subject == claims["sub"],
        )
    ).scalar_one_or_none()

    if identity is None or identity.status != "active":
        raise HTTPException(
            status_code=403,
            detail="Identity is not provisioned or is disabled.",
        )

    return AuthenticatedPrincipal(
        user_id=identity.id,
        issuer=identity.issuer,
        subject=identity.subject,
    )


def _extract_groups_claim(claims: dict) -> tuple[str, ...]:
    """Normalize optional verified string groups claim from an OIDC token."""
    raw = claims.get("groups")
    if not isinstance(raw, list):
        return ()
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            val = item.strip()
            if val and val not in seen:
                seen.add(val)
                cleaned.append(val)
    return tuple(cleaned)


def get_verified_idp_groups(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> tuple[str, ...]:
    """Extract verified OIDC groups when a valid Bearer token is present."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        return get_bound_idp_groups()
    try:
        claims = verify_oidc_token(credentials.credentials)
    except (
        OIDCConfigurationError,
        PyJWKClientConnectionError,
        InvalidTokenError,
        PyJWKClientError,
    ):
        return ()
    return _extract_groups_claim(claims)

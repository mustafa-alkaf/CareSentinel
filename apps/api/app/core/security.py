"""OpenID Connect access-token validation and the platform's role model.

Keycloak issues RS256-signed access tokens. The API validates each token locally
(signature, issuer, audience and expiry) using the realm's published signing keys,
which are cached, so no request needs a round trip to Keycloak.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from typing import Any, Protocol

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from app.core.config import get_settings

ALGORITHMS = ["RS256"]
CLOCK_SKEW_SECONDS = 30


class Role(StrEnum):
    """Realm roles. Must match infra/keycloak/caresentinel-realm.json and the seeded roles table."""

    PATIENT = "patient"
    DOCTOR = "doctor"
    NURSE = "nurse"
    RECEPTIONIST = "receptionist"
    CLINIC_ADMIN = "clinic_admin"
    PUBLIC_HEALTH_ANALYST = "public_health_analyst"


KNOWN_ROLES = frozenset(role.value for role in Role)
STAFF_ROLES = frozenset({Role.DOCTOR, Role.NURSE, Role.RECEPTIONIST, Role.CLINIC_ADMIN})
# Staff who register patients, check them in and manage the appointment book.
FRONT_DESK_ROLES = frozenset({Role.RECEPTIONIST, Role.NURSE, Role.CLINIC_ADMIN})


@dataclass(frozen=True)
class Principal:
    """The authenticated caller, derived only from a validated access token."""

    subject: str
    username: str | None
    email: str | None
    email_verified: bool
    given_name: str | None
    family_name: str | None
    roles: frozenset[str]

    def has_any_role(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))


class InvalidTokenError(Exception):
    """The token is missing, malformed, expired, or not issued for this API."""


class IdentityProviderUnavailableError(Exception):
    """The signing keys could not be fetched, so no token can be validated."""


class SigningKeySource(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any: ...


class TokenVerifier:
    def __init__(self, issuer: str, audience: str, keys: SigningKeySource) -> None:
        self.issuer = issuer
        self.audience = audience
        self._keys = keys

    def verify(self, token: str) -> Principal:
        try:
            signing_key = self._keys.get_signing_key_from_jwt(token)
        except PyJWKClientConnectionError as exc:
            raise IdentityProviderUnavailableError("Signing keys are unavailable") from exc
        except (PyJWKClientError, jwt.PyJWTError) as exc:
            raise InvalidTokenError("Token signing key is not recognized") from exc
        try:
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=ALGORITHMS,
                audience=self.audience,
                issuer=self.issuer,
                leeway=CLOCK_SKEW_SECONDS,
                options={"require": ["exp", "iat", "iss", "sub", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Token is invalid") from exc
        realm_access = claims.get("realm_access") or {}
        token_roles = realm_access.get("roles", []) if isinstance(realm_access, dict) else []
        return Principal(
            subject=str(claims["sub"]),
            username=claims.get("preferred_username"),
            email=claims.get("email"),
            email_verified=claims.get("email_verified") is True,
            given_name=claims.get("given_name"),
            family_name=claims.get("family_name"),
            # Ignore Keycloak's built-in roles (offline_access, uma_authorization, ...).
            roles=frozenset(role for role in token_roles if role in KNOWN_ROLES),
        )


@lru_cache
def get_token_verifier() -> TokenVerifier:
    settings = get_settings()
    keys = PyJWKClient(settings.oidc_jwks_url, cache_keys=True, lifespan=300, timeout=5)
    return TokenVerifier(settings.OIDC_ISSUER, settings.OIDC_AUDIENCE, keys)

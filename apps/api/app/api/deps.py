"""Authentication and authorization dependencies for route handlers."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import (
    IdentityProviderUnavailableError,
    InvalidTokenError,
    Principal,
    TokenVerifier,
    get_token_verifier,
)
from app.db.session import get_db
from app.services.identity import sync_user

bearer_scheme = HTTPBearer(auto_error=False, description="Keycloak access token")
UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def get_optional_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
    db: Annotated[Session, Depends(get_db)],
) -> Principal | None:
    """Return the caller if a token was sent. A token that is sent but invalid is always rejected."""
    if credentials is None:
        return None
    try:
        principal = verifier.verify(credentials.credentials)
    except InvalidTokenError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Invalid or expired access token", UNAUTHORIZED_HEADERS
        ) from exc
    except IdentityProviderUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Identity provider is unavailable") from exc
    user = sync_user(db, principal)
    # Read by the request middleware to attribute the audit event.
    request.state.principal = principal
    request.state.user_id = user.id
    return principal


def get_current_principal(
    principal: Annotated[Principal | None, Depends(get_optional_principal)],
) -> Principal:
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required", UNAUTHORIZED_HEADERS)
    return principal


def require_roles(*roles: str) -> Callable[[Principal], Principal]:
    """Allow the request only if the caller holds at least one of ``roles``."""

    def dependency(principal: Annotated[Principal, Depends(get_current_principal)]) -> Principal:
        if not principal.has_any_role(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
        return principal

    return dependency


def current_user_id(request: Request, principal: Annotated[Principal, Depends(get_current_principal)]) -> uuid.UUID:
    """Internal id of the signed-in user (provisioned by ``get_optional_principal``)."""
    user_id: uuid.UUID = request.state.user_id
    return user_id


CurrentUserId = Annotated[uuid.UUID, Depends(current_user_id)]
CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
OptionalPrincipal = Annotated[Principal | None, Depends(get_optional_principal)]
DbSession = Annotated[Session, Depends(get_db)]

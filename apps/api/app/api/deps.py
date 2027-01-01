"""Authentication and authorization dependencies for route handlers."""

import pickle
import uuid
from collections.abc import Callable
from dataclasses import replace
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.security import (
    KNOWN_ROLES,
    IdentityProviderUnavailableError,
    InvalidTokenError,
    Principal,
    TokenVerifier,
    get_token_verifier,
)
from app.db.session import get_db
from app.llm.gateway import Gateway
from app.llm.gateway import get_gateway as process_gateway
from app.llm.recording import DatabaseRecorder
from app.ml.bundle import load_bundle
from app.services.identity import sync_user
from app.services.triage_pipeline import ConditionRanker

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
    """Allow the request only if the caller holds at least one of ``roles``.

    The roles are recorded on the returned dependency as ``required_roles`` so that the
    permission table in `app.api.surface` can be read off the application itself rather
    than maintained by hand beside it.
    """

    def dependency(principal: Annotated[Principal, Depends(get_current_principal)]) -> Principal:
        if not principal.has_any_role(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
        return principal

    dependency.required_roles = tuple(sorted(str(role) for role in roles))  # type: ignore[attr-defined]
    return dependency


def require_any_role() -> Callable[[Principal], Principal]:
    """Allow any caller the clinic has given a part to play, and nobody else.

    Keycloak will issue a perfectly valid token to an account that exists and has not been
    given a role yet — a staff member half set up, or a registration that stopped partway.
    Such a caller is authenticated and entitled to nothing. Routes everyone needs, such as
    the directory a patient books from, say so with this rather than by asking only for a
    token, so that "anyone who is signed in" never quietly means "anyone with an account".
    """
    return require_roles(*sorted(KNOWN_ROLES))


def current_user_id(request: Request, principal: Annotated[Principal, Depends(get_current_principal)]) -> uuid.UUID:
    """Internal id of the signed-in user (provisioned by ``get_optional_principal``)."""
    user_id: uuid.UUID = request.state.user_id
    return user_id


def get_gateway(request: Request, db: Annotated[Session, Depends(get_db)]) -> Gateway:
    """The model gateway for this request, logging its calls against this request's id.

    The backend is chosen once per process (see `app.llm.gateway.get_gateway`); what is built per
    request is the recorder, so that every call made while serving a request is traceable back to
    it. The recorder gets a session factory bound to the same database as this request — the same
    database, a transaction of its own. The log of what a model did has to survive a request that
    only reads, and a write held open for the rest of the request deadlocks SQLite against the
    audit event written at the end of it (see `app.llm.recording.DatabaseRecorder`).
    """
    request_id = getattr(request.state, "request_id", None)
    sessions = sessionmaker(bind=db.get_bind(), class_=Session, expire_on_commit=False)
    return replace(process_gateway(), recorder=DatabaseRecorder(sessions, request_id=request_id))


@lru_cache
def _symptom_ranker() -> ConditionRanker:
    """The retrained, calibrated classifier, loaded once per process.

    Its bundle is a build artifact rather than a committed file, so it may simply not be there:
    that is an operational state with an instruction attached, not a server fault, and the caller
    is told to run `make train` rather than shown a stack trace.
    """
    return load_bundle(get_settings().SYMPTOM_MODEL_PATH)


def get_ranker() -> ConditionRanker:
    try:
        return _symptom_ranker()
    except (OSError, TypeError, ValueError, pickle.UnpicklingError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The symptom model has not been built on this machine. Run `make train` to build it.",
        ) from error


CurrentUserId = Annotated[uuid.UUID, Depends(current_user_id)]
CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
OptionalPrincipal = Annotated[Principal | None, Depends(get_optional_principal)]
DbSession = Annotated[Session, Depends(get_db)]
LlmGateway = Annotated[Gateway, Depends(get_gateway)]
SymptomRanker = Annotated[ConditionRanker, Depends(get_ranker)]

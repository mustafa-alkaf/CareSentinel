"""Authentication and authorization dependencies for route handlers."""

import pickle
import uuid
from collections.abc import Callable
from dataclasses import replace
from functools import lru_cache
from time import monotonic
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.limits import Allowance, SlidingWindow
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


# --- Rate limiting ------------------------------------------------------------------------
# Applied only where a request costs something real: the endpoints that occupy the local
# language model, and the public symptom checker, which anybody can reach. See
# `app/core/limits.py` for the mechanism and for what counting per process does not defend
# against.

ASSISTANT_LIMIT = "assistant"
PUBLIC_LIMIT = "public"


def build_rate_limits(settings: Settings) -> dict[str, SlidingWindow]:
    """The named limiters for one process, built from configuration."""
    window = settings.RATE_LIMIT_WINDOW_SECONDS
    return {
        ASSISTANT_LIMIT: SlidingWindow(Allowance(settings.RATE_LIMIT_ASSISTANT_REQUESTS, window)),
        PUBLIC_LIMIT: SlidingWindow(Allowance(settings.RATE_LIMIT_PUBLIC_REQUESTS, window)),
    }


def _caller(request: Request, principal: Principal | None) -> str:
    """What a caller is counted as.

    A signed-in caller is their token's subject, so the limit follows the account and not the
    network: a clinic behind one address is not one caller. Everybody else is their address,
    which is all that is known about them — and which several people may share.
    """
    if principal is not None:
        return f"sub:{principal.subject}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def within_rate_limit(name: str) -> Callable[..., None]:
    """Refuse a caller who has asked too often, before any work is done for them."""

    def dependency(
        request: Request,
        principal: Annotated[Principal | None, Depends(get_optional_principal)],
    ) -> None:
        if not get_settings().RATE_LIMIT_ENABLED:
            return
        limiter: SlidingWindow = request.app.state.rate_limits[name]
        decision = limiter.check(_caller(request, principal), monotonic())
        if decision.refused:
            # The limit and the window are in the message: a caller who is being refused should
            # not have to guess how long to wait, or read the source to find out.
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Too many requests. This endpoint allows {limiter.allowance.description}.",
                {"Retry-After": str(decision.retry_after)},
            )

    return dependency


AssistantRateLimit = Depends(within_rate_limit(ASSISTANT_LIMIT))
PublicRateLimit = Depends(within_rate_limit(PUBLIC_LIMIT))

CurrentUserId = Annotated[uuid.UUID, Depends(current_user_id)]
CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
OptionalPrincipal = Annotated[Principal | None, Depends(get_optional_principal)]
DbSession = Annotated[Session, Depends(get_db)]
LlmGateway = Annotated[Gateway, Depends(get_gateway)]
SymptomRanker = Annotated[ConditionRanker, Depends(get_ranker)]

"""What the API exposes, and what each route demands of its caller.

Authorization in this codebase is declared route by route, which means a route can be
added without any declaration at all — and a missing guard looks exactly like a route
nobody has written a test for yet. This module reads the guards back off the running
application, so the question "what is open?" has an answer that is computed rather than
remembered.

It reports, per route, whether reaching the handler requires a validated access token,
and which roles the guards ask for. Two things it deliberately does not claim:

* **It sees dependencies, not handler bodies.** A route that admits any signed-in caller
  and then decides for itself — the patient reading their own record, the doctor needing
  a care relationship (ADR 0008) — is reported as authenticated with no required roles.
  That is honest: the guard it carries really is "be someone".
* **It is a statement about the door, not the room.** `tests/test_api_surface.py` asserts
  the door is shut; the tests beside each feature assert who is let through.

The one route whose authentication is not a dependency is the queue's WebSocket: a browser
cannot set an Authorization header on a WebSocket, so it sends its token as the first
message and the handler closes the socket if it does not arrive (ADR 0006). It is listed
in `ANONYMOUS_BY_DESIGN` with that reason, where a reader will see it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, APIWebSocketRoute

from app.api.deps import get_current_principal, get_optional_principal
from app.core.security import KNOWN_ROLES

#: Routes that serve a caller who has sent no token, and why each one may.
#: A route not in this mapping must require authentication; a route in it must not.
ANONYMOUS_BY_DESIGN: dict[tuple[str, str], str] = {
    ("GET", "/"): "Names the service and points at its documentation.",
    ("GET", "/api/v1/health"): "Liveness for a load balancer, which holds no credentials.",
    ("GET", "/api/v1/platform"): "The build and the reference-data versions this process is running.",
    ("GET", "/api/v1/symptoms"): "Reference vocabulary, needed to fill in the public symptom checker.",
    ("GET", "/api/v1/symptoms/{symptom_id}"): "Reference vocabulary.",
    ("GET", "/api/v1/conditions"): "Reference vocabulary.",
    ("GET", "/api/v1/conditions/{condition_id}"): "Reference vocabulary.",
    ("POST", "/api/v1/assessments"): "A member of the public may check symptoms without an account.",
    ("POST", "/api/v1/assessments/predict"): "The same check, which is the point of the public entry.",
    ("GET", "/api/v1/assessments/{assessment_id}"): (
        "Read back by whoever holds the identifier, which is the anonymous caller's only way "
        "to return to their own assessment. An assessment holds symptoms and a prediction and "
        "no identity, and the identifier is a random UUID, never a number in sequence."
    ),
    ("GET", "/api/v1/assessments/{assessment_id}/result"): "The same assessment, by the same identifier.",
    ("WEBSOCKET", "/api/v1/queue/events"): (
        "Authenticates on its first message instead of on a header, which a browser cannot set "
        "on a WebSocket; the handler closes the socket if no valid token arrives."
    ),
}

WEBSOCKET = "WEBSOCKET"
_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})
#: Paths FastAPI serves for its own documentation, which are not part of the clinical API.
_DOCUMENTATION_PATHS = frozenset({"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"})


@dataclass(frozen=True)
class Endpoint:
    """One method on one path, with the access it demands."""

    method: str
    path: str
    name: str
    authenticated: bool
    roles: tuple[str, ...]

    @property
    def key(self) -> tuple[str, str]:
        return (self.method, self.path)

    @property
    def audience(self) -> str:
        """Who may reach the handler, as a phrase for the generated table."""
        if not self.authenticated:
            return "anyone"
        if not self.roles:
            return "any signed-in user"
        if set(self.roles) == set(KNOWN_ROLES):
            return "any role"
        return ", ".join(self.roles)


def _dependants(dependant: Dependant) -> Iterator[Dependant]:
    yield dependant
    for sub in dependant.dependencies:
        yield from _dependants(sub)


def _routes(router: Any, prefix: str = "", inherited: Sequence[Any] = ()) -> Iterator[tuple[str, Any, tuple[Any, ...]]]:
    """Yield ``(full path, route, dependencies inherited from enclosing routers)``.

    A router included into another does not rewrite its routes' paths: the prefix and any
    router-level dependencies live on the wrapper that FastAPI puts in their place, so both
    are carried down by hand here.
    """
    for route in getattr(router, "routes", []):
        context = getattr(route, "include_context", None)
        if context is not None:
            yield from _routes(
                context.included_router,
                prefix + (context.prefix or ""),
                tuple(inherited) + tuple(context.dependencies or ()),
            )
        elif isinstance(route, APIRoute | APIWebSocketRoute):
            yield prefix + route.path, route, tuple(inherited)


def _access(route: Any, inherited: tuple[Any, ...]) -> tuple[bool, tuple[str, ...]]:
    calls = [dependant.call for dependant in _dependants(route.dependant)]
    calls.extend(dependency.dependency for dependency in inherited)
    authenticated = get_current_principal in calls
    roles: set[str] = set()
    for call in calls:
        roles.update(getattr(call, "required_roles", ()))
    # A role guard depends on the authenticating dependency, so this is belt and braces; it
    # matters if anyone ever writes a guard that checks roles without requiring a principal.
    return authenticated or bool(roles), tuple(sorted(roles))


def surface(app: FastAPI) -> tuple[Endpoint, ...]:
    """Every route the application serves, ordered by path then method."""
    endpoints: list[Endpoint] = []
    for path, route, inherited in _routes(app.router):
        if path in _DOCUMENTATION_PATHS:
            continue
        authenticated, roles = _access(route, inherited)
        methods = [WEBSOCKET] if isinstance(route, APIWebSocketRoute) else sorted(route.methods - _IGNORED_METHODS)
        for method in methods:
            endpoints.append(
                Endpoint(
                    method=method,
                    path=path,
                    name=route.name,
                    authenticated=authenticated,
                    roles=roles,
                )
            )
    return tuple(sorted(endpoints, key=lambda endpoint: (endpoint.path, endpoint.method)))


def optional_principal_routes(app: FastAPI) -> tuple[Endpoint, ...]:
    """Routes that read a token if one is sent but do not require it.

    Sent and invalid is still rejected (`get_optional_principal`), so these are the routes
    where a caller may be anonymous *or* known — the public symptom checker, which records
    the assessment against the patient when one is signed in.
    """
    known = {
        path
        for path, route, inherited in _routes(app.router)
        if get_optional_principal in [dependant.call for dependant in _dependants(route.dependant)]
        or any(dependency.dependency is get_optional_principal for dependency in inherited)
    }
    return tuple(endpoint for endpoint in surface(app) if endpoint.path in known and not endpoint.authenticated)


def as_markdown(app: FastAPI) -> str:
    """The permission table, generated from the application for `docs/api-surface.md`."""
    endpoints = surface(app)
    open_routes = [endpoint for endpoint in endpoints if not endpoint.authenticated]
    lines = [
        "# API surface",
        "",
        "<!-- Generated by `python -m scripts.api_surface`. Do not edit by hand. -->",
        "",
        "Every route this API serves and the access it demands, read off the application itself",
        "(`app/api/surface.py`). A route reported as *any signed-in user* carries no role guard:",
        "either it serves the caller's own record, or it decides inside the handler — see the tests",
        "beside that feature for who is actually let through.",
        "",
        f"{len(endpoints)} routes, of which {len(open_routes)} answer a caller who has sent no token.",
        "",
        "## Open to anyone",
        "",
        "| Method | Path | Why |",
        "|---|---|---|",
    ]
    for endpoint in open_routes:
        reason = ANONYMOUS_BY_DESIGN.get(endpoint.key, "**Undeclared — see `ANONYMOUS_BY_DESIGN`.**")
        lines.append(f"| {endpoint.method} | `{endpoint.path}` | {reason} |")
    lines += [
        "",
        "## Requires a validated access token",
        "",
        "| Method | Path | Roles |",
        "|---|---|---|",
    ]
    for endpoint in endpoints:
        if endpoint.authenticated:
            lines.append(f"| {endpoint.method} | `{endpoint.path}` | {endpoint.audience} |")
    return "\n".join(lines) + "\n"

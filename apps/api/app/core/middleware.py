"""Request correlation, access logging and audit recording for every HTTP request."""

import logging
import re
import uuid
from time import perf_counter

from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import RequestResponseEndpoint

from app.core.logging import request_id_var
from app.services.audit import AuditRecord, AuditSink, database_sink, write_audit

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
logger = logging.getLogger("caresentinel.access")


def _request_id(request: Request) -> str:
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    # Accept a caller's id for end-to-end tracing, but never trust arbitrary text into logs.
    return incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex


def _route_template(request: Request) -> str:
    """Return the matched route with placeholders (``/api/v1/assessments/{assessment_id}``).

    Templates, not concrete paths, keep logs and audit events low-cardinality. Routes of
    included routers carry only their own path, so the router prefix is recovered from
    the request path.
    """
    route = request.scope.get("route")
    template = getattr(route, "path_format", None) or getattr(route, "path", None)
    if not template:
        return "unmatched"
    path = request.scope.get("path", "")
    try:
        concrete = template.format(**request.scope.get("path_params", {}))
    except (KeyError, IndexError, ValueError):
        return template
    return path[: -len(concrete)] + template if concrete and path.endswith(concrete) else template


def install_request_middleware(app: FastAPI) -> None:
    if not hasattr(app.state, "audit_sink"):
        app.state.audit_sink = database_sink

    @app.middleware("http")
    async def request_context(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = _request_id(request)
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            duration_ms = round((perf_counter() - started) * 1000, 2)
            route = _route_template(request)
            logger.info(
                "request_completed",
                extra={
                    "method": request.method,
                    "route": route,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            principal = getattr(request.state, "principal", None)
            if principal is not None:
                sink: AuditSink = request.app.state.audit_sink
                record = AuditRecord(
                    actor_user_id=getattr(request.state, "user_id", None),
                    action=f"{request.method} {route}",
                    request_id=request_id,
                    ip_address=request.client.host if request.client else None,
                    user_agent=request.headers.get("user-agent"),
                    details={
                        "status_code": status_code,
                        "duration_ms": duration_ms,
                        "roles": sorted(principal.roles),
                        # Record identifiers (never names or other content) answer "who opened patient X?".
                        "path_params": {k: str(v) for k, v in request.scope.get("path_params", {}).items()},
                    },
                )
                await run_in_threadpool(write_audit, sink, record)
            request_id_var.reset(token)

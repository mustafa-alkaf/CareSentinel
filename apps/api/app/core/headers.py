"""Response headers that tell a browser what this API is not.

This is a JSON API. It is never framed, never navigated to as a document, never a source of
scripts, and its replies are never anything but what their `Content-Type` says. Saying so in
headers costs nothing and removes a family of attacks that depend on a browser guessing: a
reply sniffed as HTML and executed, the API framed inside another site to borrow a click, a
referrer carrying a patient identifier out to whatever the user opens next.

Two of them need an argument rather than a default.

**The content security policy is `default-src 'none'`** — nothing may load, because nothing
should: a JSON reply has no resources. This breaks the interactive documentation, which loads
Swagger UI from a CDN, so those paths are exempt and named here. A deployment that does not
want a CDN-loading page at all turns the documentation off (`API_DOCS_ENABLED=false`), which
is what a production deployment should do and is not the default here, because this is a
research preview whose documentation is the point.

**HSTS is sent only when told to.** Sending `Strict-Transport-Security` over plain HTTP is
meaningless, and sending it from a development machine on localhost pins a browser to HTTPS
for a host that does not serve it — a self-inflicted outage that is tedious to undo. It is
therefore off unless `HTTPS_ONLY` is set, which a deployment behind a TLS terminator sets.
"""

from __future__ import annotations

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint

from app.core.config import Settings

#: A JSON API loads nothing, frames nothing and is framed by nobody.
API_CONTENT_SECURITY_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
#: The interactive documentation is a real HTML page that loads Swagger UI and its styles from a
#: CDN. It is still not framed, and it still may not be a form target.
DOCS_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
    "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' https://fastapi.tiangolo.com data:; "
    "font-src 'self' https://cdn.jsdelivr.net; "
    "connect-src 'self'"
)
#: Paths that serve FastAPI's own documentation rather than the API.
DOCUMENTATION_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})

ONE_YEAR = 31_536_000

BASE_HEADERS = {
    # Never re-interpret a reply as a type it did not declare.
    "X-Content-Type-Options": "nosniff",
    # Legacy, and still honoured by some browsers; frame-ancestors above is the real rule.
    "X-Frame-Options": "DENY",
    # A URL here can carry a patient identifier. It does not travel to the next site.
    "Referrer-Policy": "no-referrer",
    # This API has no use for a camera, a microphone, a location or a payment handler.
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    # A reply about a patient is not something to keep on disk or in a shared cache.
    "Cache-Control": "no-store",
}


def security_headers(path: str, settings: Settings) -> dict[str, str]:
    """The headers for a reply served at `path`."""
    headers = dict(BASE_HEADERS)
    documentation = path in DOCUMENTATION_PATHS
    headers["Content-Security-Policy"] = DOCS_CONTENT_SECURITY_POLICY if documentation else API_CONTENT_SECURITY_POLICY
    if documentation:
        # The documentation page holds nothing about anybody and may be cached.
        headers.pop("Cache-Control")
    if settings.HTTPS_ONLY:
        headers["Strict-Transport-Security"] = f"max-age={ONE_YEAR}; includeSubDomains"
    return headers


def install_security_headers(app: FastAPI, settings: Settings) -> None:
    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        for name, value in security_headers(request.url.path, settings).items():
            # Never overwrite a header a route set deliberately: a download that wants to be
            # cached, or an endpoint that has its own policy, has already said so.
            response.headers.setdefault(name, value)
        return response

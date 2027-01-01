"""Rate limits and response headers: the two things that protect the API from its callers.

The rate limiter is tested twice over — once as a mechanism, with an injected clock, because a
time-based rule tested by sleeping is slow and still flaky; and once through the API, because a
limit that is declared and never reached protects nothing.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import ASSISTANT_LIMIT, PUBLIC_LIMIT, build_rate_limits
from app.core.config import get_settings
from app.core.headers import (
    API_CONTENT_SECURITY_POLICY,
    BASE_HEADERS,
    DOCS_CONTENT_SECURITY_POLICY,
    install_security_headers,
    security_headers,
)
from app.core.limits import Allowance, SlidingWindow
from app.main import app

# --- The mechanism -----------------------------------------------------------------------


def test_an_allowance_must_permit_something():
    with pytest.raises(ValueError):
        Allowance(requests=0, seconds=60)
    with pytest.raises(ValueError):
        Allowance(requests=5, seconds=0)


def test_a_caller_is_allowed_up_to_the_limit_and_then_refused():
    window = SlidingWindow(Allowance(requests=3, seconds=60))
    allowed = [window.check("alice", now=0.0) for _ in range(3)]
    assert [decision.allowed for decision in allowed] == [True, True, True]
    assert [decision.remaining for decision in allowed] == [2, 1, 0]

    refused = window.check("alice", now=0.0)
    assert refused.refused and refused.remaining == 0


def test_one_caller_spending_their_allowance_does_not_spend_another_s():
    window = SlidingWindow(Allowance(requests=1, seconds=60))
    assert window.check("alice", now=0.0).allowed
    assert window.check("alice", now=0.0).refused
    assert window.check("bob", now=0.0).allowed


def test_the_window_slides_rather_than_resetting_on_a_boundary():
    """A fixed window lets a caller spend twice the rate across its edge; a sliding one does not.

    Three requests at second 0 and three more at second 61 is fine: the first three have left
    the window. Three at second 0 and three at second 59 is not, which is exactly the burst a
    fixed window would have allowed.
    """
    window = SlidingWindow(Allowance(requests=3, seconds=60))
    for _ in range(3):
        assert window.check("alice", now=0.0).allowed
    assert window.check("alice", now=59.0).refused
    assert window.check("alice", now=60.5).allowed


def test_a_refused_caller_is_told_when_the_next_slot_opens():
    window = SlidingWindow(Allowance(requests=2, seconds=60))
    window.check("alice", now=0.0)
    window.check("alice", now=30.0)
    refused = window.check("alice", now=31.0)
    # The oldest request, at second 0, frees its slot at second 60: 29 seconds away, rounded up.
    assert refused.retry_after == 30
    assert window.check("alice", now=61.0).allowed


def test_a_caller_who_stops_calling_is_forgotten():
    """Otherwise a clinic's worth of users accumulates in memory for as long as the process runs."""
    window = SlidingWindow(Allowance(requests=5, seconds=60))
    window.check("alice", now=0.0)
    window.check("bob", now=50.0)
    assert window.callers == 2

    window.tidy(now=61.0)
    assert window.callers == 1  # alice's only request has fallen out of the window
    window.tidy(now=200.0)
    assert window.callers == 0


# --- Through the API ---------------------------------------------------------------------


def _limit(name: str) -> int:
    return app.state.rate_limits[name].allowance.requests


def test_the_public_symptom_checker_refuses_a_caller_who_asks_too_often(client):
    allowance = _limit(PUBLIC_LIMIT)
    payload = {"session_identifier": "load-test", "source": "web", "disclaimer_acknowledged": True}
    for _ in range(allowance):
        assert client.post("/api/v1/assessments", json=payload).status_code == 201

    refused = client.post("/api/v1/assessments", json=payload)
    assert refused.status_code == 429
    assert "Retry-After" in refused.headers
    assert int(refused.headers["Retry-After"]) > 0
    assert str(allowance) in refused.json()["detail"]


def test_a_rate_limited_endpoint_still_answers_a_different_caller(client, make_token):
    """The limit follows the account, not the clinic: one busy user does not close the door."""
    busy = make_token(roles=["doctor"], subject="doctor-busy")
    other = make_token(roles=["doctor"], subject="doctor-other")
    question = {"question": "What is the advice for a fever?"}
    for _ in range(_limit(ASSISTANT_LIMIT)):
        client.post("/api/v1/assistant/knowledge/ask", json=question, headers={"Authorization": f"Bearer {busy}"})

    assert (
        client.post(
            "/api/v1/assistant/knowledge/ask", json=question, headers={"Authorization": f"Bearer {busy}"}
        ).status_code
        == 429
    )
    assert (
        client.post(
            "/api/v1/assistant/knowledge/ask", json=question, headers={"Authorization": f"Bearer {other}"}
        ).status_code
        != 429
    )


def test_a_caller_with_no_permission_is_refused_before_they_spend_anything(client, make_token):
    """A refusal must not cost the refused caller their allowance, or a limit becomes a lockout.

    A receptionist cannot ask the knowledge endpoint. If the limiter ran first, anybody could
    exhaust another account's allowance by sending requests it was never allowed to make.
    """
    receptionist = make_token(roles=["receptionist"], subject="reception-1")
    headers = {"Authorization": f"Bearer {receptionist}"}
    question = {"question": "What is the advice for a fever?"}
    for _ in range(_limit(ASSISTANT_LIMIT) + 5):
        assert client.post("/api/v1/assistant/knowledge/ask", json=question, headers=headers).status_code == 403

    doctor = make_token(roles=["doctor"], subject="reception-1")  # the same subject, now permitted
    assert (
        client.post(
            "/api/v1/assistant/knowledge/ask", json=question, headers={"Authorization": f"Bearer {doctor}"}
        ).status_code
        != 429
    )


def test_reading_a_patient_record_is_not_rate_limited(client, make_token):
    """The limit is on what is expensive, not on everything. A clinic reads all day."""
    doctor = make_token(roles=["doctor"], subject="doctor-reader")
    headers = {"Authorization": f"Bearer {doctor}"}
    for _ in range(_limit(ASSISTANT_LIMIT) + 10):
        assert client.get("/api/v1/patients?search=nobody", headers=headers).status_code == 200


def test_the_limit_can_be_turned_off(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    payload = {"session_identifier": "off", "source": "web", "disclaimer_acknowledged": True}
    for _ in range(_limit(PUBLIC_LIMIT) + 3):
        assert client.post("/api/v1/assessments", json=payload).status_code == 201


def test_the_configured_allowance_is_what_the_api_enforces():
    class Configured:
        RATE_LIMIT_WINDOW_SECONDS = 120.0
        RATE_LIMIT_ASSISTANT_REQUESTS = 7
        RATE_LIMIT_PUBLIC_REQUESTS = 3

    limits = build_rate_limits(Configured())  # type: ignore[arg-type]
    assert limits[ASSISTANT_LIMIT].allowance == Allowance(7, 120.0)
    assert limits[PUBLIC_LIMIT].allowance == Allowance(3, 120.0)
    assert limits[PUBLIC_LIMIT].allowance.description == "3 requests per 120 seconds"


# --- Response headers --------------------------------------------------------------------


def test_every_reply_says_this_api_loads_nothing_and_is_framed_by_nobody(client):
    response = client.get("/api/v1/health")
    assert response.headers["Content-Security-Policy"] == API_CONTENT_SECURITY_POLICY
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"


def test_a_refusal_carries_the_same_headers_as_an_answer(client, make_token):
    """An error page is a page: the headers are no use if they are only on the happy path."""
    for response in (
        client.get("/api/v1/patients"),  # 401
        client.get("/api/v1/audit-events", headers={"Authorization": f"Bearer {make_token(roles=['patient'])}"}),
        client.get("/api/v1/nothing-here"),  # 404
    ):
        assert response.status_code >= 400
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Content-Security-Policy"] == API_CONTENT_SECURITY_POLICY


def test_a_reply_about_a_patient_is_never_stored_by_a_shared_cache(client, make_token):
    response = client.get(
        "/api/v1/patients?search=nobody", headers={"Authorization": f"Bearer {make_token(roles=['doctor'])}"}
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


def test_the_documentation_page_may_load_swagger_and_nothing_else_may(client):
    """The one page that is a document rather than a reply, and the only policy that allows a CDN."""
    assert client.get("/docs").headers["Content-Security-Policy"] == DOCS_CONTENT_SECURITY_POLICY
    assert "cdn.jsdelivr.net" in DOCS_CONTENT_SECURITY_POLICY
    assert "cdn.jsdelivr.net" not in API_CONTENT_SECURITY_POLICY
    # It holds nothing about anybody, so it is allowed to be cached.
    assert "Cache-Control" not in client.get("/docs").headers


def test_hsts_is_sent_only_where_it_means_something():
    class Plain:
        HTTPS_ONLY = False

    class Terminated:
        HTTPS_ONLY = True

    assert "Strict-Transport-Security" not in security_headers("/api/v1/health", Plain())  # type: ignore[arg-type]
    sent = security_headers("/api/v1/health", Terminated())["Strict-Transport-Security"]  # type: ignore[arg-type]
    assert sent == "max-age=31536000; includeSubDomains"


def test_a_route_that_sets_a_header_itself_keeps_it():
    """The middleware fills gaps; it does not overrule a route that has already decided."""
    probe = FastAPI()

    @probe.get("/download")
    def _download() -> dict[str, str]:
        return {}

    @probe.middleware("http")
    async def _set_cache(request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers["Cache-Control"] = "public, max-age=60"
        return response

    class Plain:
        HTTPS_ONLY = False

    install_security_headers(probe, Plain())  # type: ignore[arg-type]
    with TestClient(probe) as probe_client:
        response = probe_client.get("/download")
    assert response.headers["Cache-Control"] == "public, max-age=60"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_the_base_headers_do_not_promise_anything_about_transport():
    """HSTS belongs to the deployment, never to the defaults: see the module docstring."""
    assert not any(name.lower().startswith("strict-transport") for name in BASE_HEADERS)

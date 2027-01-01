"""Authorization, tested over the whole API at once rather than route by route.

The tests beside each feature check that the right caller is let through. These check the
complement, which no feature test can: that nothing is let through by accident. They walk
every route the application serves, so a route added tomorrow is covered today — a new
endpoint with no guard fails `test_every_open_route_is_one_that_was_written_down`, and a
guard that names the wrong role fails the matrix.

Two of them are black-box: they send real requests through the full stack, so they would
catch a guard that is declared and then not reached.
"""

import re
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI

from app.api.deps import require_roles
from app.api.surface import ANONYMOUS_BY_DESIGN, WEBSOCKET, Endpoint, as_markdown, optional_principal_routes, surface
from app.core.security import KNOWN_ROLES, Role
from app.main import app

#: Every path parameter a guarded route takes is an identifier of a stored row. A request
#: that is refused is refused before anything is looked up, so one unused identifier serves
#: for all of them; nothing in these tests depends on a row existing.
ABSENT = "00000000-0000-0000-0000-000000000000"
#: tests/ -> apps/api -> apps -> the repository root.
SURFACE_DOC = Path(__file__).resolve().parents[3] / "docs" / "api-surface.md"


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", ABSENT, path)


def _guarded() -> list[Endpoint]:
    return [e for e in surface(app) if e.authenticated and e.method != WEBSOCKET]


def _identify(endpoint: Endpoint) -> str:
    return f"{endpoint.method} {endpoint.path}"


def test_every_open_route_is_one_that_was_written_down():
    """A route that answers an anonymous caller must say, in the code, why it may.

    This is the test that fails when a route is added without a guard: it appears as open,
    it is not in the written list, and the only ways to make it pass are to guard it or to
    argue in writing that it needs no guard.
    """
    open_now = {e.key for e in surface(app) if not e.authenticated}
    assert open_now == set(ANONYMOUS_BY_DESIGN), {
        "undeclared": sorted(open_now - set(ANONYMOUS_BY_DESIGN)),
        "declared but now guarded": sorted(set(ANONYMOUS_BY_DESIGN) - open_now),
    }


def test_the_reason_given_for_an_open_route_is_a_sentence_somebody_wrote():
    for key, reason in ANONYMOUS_BY_DESIGN.items():
        assert len(reason) > 20 and reason.endswith("."), key


@pytest.mark.parametrize("endpoint", _guarded(), ids=_identify)
def test_a_guarded_route_refuses_a_caller_who_sends_no_token(client, endpoint):
    response = client.request(endpoint.method, _concrete(endpoint.path))
    assert response.status_code == 401, response.text
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("endpoint", [e for e in _guarded() if e.roles], ids=_identify)
def test_a_role_guard_refuses_every_role_it_does_not_name(client, make_token, endpoint):
    """The authorization matrix: each guarded route against each role it does not admit.

    A role the guard does not name is refused with 403 whatever else is wrong with the
    request — no body, an identifier that matches nothing — because permission is decided
    before any of that is read. That ordering is what makes this test possible, and it is
    also what keeps a refused caller from learning whether a row exists.
    """
    for role in sorted(KNOWN_ROLES - set(endpoint.roles)):
        response = client.request(
            endpoint.method,
            _concrete(endpoint.path),
            headers={"Authorization": f"Bearer {make_token(roles=[role])}"},
        )
        assert response.status_code == 403, f"{role} reached {_identify(endpoint)}: {response.status_code}"


#: The one route a caller with no role may reach, and why. `/me` answers "who am I, and what
#: am I allowed to do?" — a question whose honest answer, for an account nobody has given a
#: role to, is "nothing". Refusing it would leave such a caller with an error and no way to
#: learn what is wrong, and it returns only the claims already in the caller's own token.
ROLELESS_MAY_REACH = {("GET", "/api/v1/me")}


@pytest.mark.parametrize("endpoint", _guarded(), ids=_identify)
def test_no_route_admits_a_signed_in_caller_who_holds_no_role_at_all(client, make_token, endpoint):
    """A verified account with no role assigned yet must not be treated as a colleague.

    Keycloak issues a perfectly valid token to a user nobody has given a role to: a staff
    member half set up, a registration that stopped partway. Such a caller is authenticated
    and entitled to nothing. This is the test that made `require_any_role` necessary — the
    clinic's departments, its doctors, the symptom vocabulary and the assistant's state were
    all readable by an account in that state, because "signed in" had been taken to mean
    "entitled".
    """
    response = client.request(
        endpoint.method,
        _concrete(endpoint.path),
        headers={"Authorization": f"Bearer {make_token(roles=[])}"},
    )
    refused = not (200 <= response.status_code < 300)
    assert refused is (endpoint.key not in ROLELESS_MAY_REACH), (
        f"a role-less caller got {response.status_code} from {_identify(endpoint)}"
    )


def test_every_role_a_guard_names_is_a_role_the_realm_issues():
    """A mistyped role in a guard locks everyone out, silently and for good.

    `Role` is a `StrEnum`, so `require_roles("clinic-admin")` type-checks and is never
    equal to anything in a token. Nothing else would notice: every caller is simply
    refused, which looks exactly like a route working correctly.
    """
    for endpoint in surface(app):
        unknown = set(endpoint.roles) - KNOWN_ROLES
        assert not unknown, f"{_identify(endpoint)} asks for {sorted(unknown)}"


def test_the_analyst_role_reaches_the_surveillance_screens_and_no_patient_record():
    """The separation RQ3 rests on: population health is not a way into the clinical record.

    Spelled out here rather than left to the matrix, because it is the claim the thesis
    makes about this role and not an accident of how the routes happen to be guarded.
    """
    analyst = Role.PUBLIC_HEALTH_ANALYST.value
    reachable = {e.path for e in surface(app) if analyst in e.roles}
    assert any(path.startswith("/api/v1/surveillance/") for path in reachable)
    assert not [path for path in reachable if path.startswith("/api/v1/patients")]
    assert not [path for path in reachable if path.startswith("/api/v1/encounters")]


def test_the_public_symptom_checker_is_the_only_place_a_caller_may_be_either():
    """Anonymous-or-signed-in is a state with its own bugs; keep it to the one entry point."""
    paths = {e.path for e in optional_principal_routes(app)}
    assert paths == {
        "/api/v1/health",
        "/api/v1/platform",
        "/api/v1/symptoms",
        "/api/v1/symptoms/{symptom_id}",
        "/api/v1/conditions",
        "/api/v1/conditions/{condition_id}",
        "/api/v1/assessments",
        "/api/v1/assessments/predict",
        "/api/v1/assessments/{assessment_id}",
        "/api/v1/assessments/{assessment_id}/result",
    }


def test_the_published_permission_table_matches_the_application():
    """`docs/api-surface.md` is generated; a stale copy is a wrong answer, not a late one."""
    published = SURFACE_DOC.read_text()
    assert published == as_markdown(app), "Run `python -m scripts.api_surface` and commit the result."


# --- The tool itself ---------------------------------------------------------
# Everything above trusts `surface()` to see a route with no guard. These check that it
# does, against an application whose answer is known, because a blind inventory would make
# every test above pass.


def test_the_inventory_reports_an_unguarded_route_as_open():
    probe = FastAPI()

    @probe.get("/open")
    def _open() -> dict[str, str]:
        return {}

    @probe.get("/guarded", dependencies=[Depends(require_roles(Role.DOCTOR))])
    def _guarded_route() -> dict[str, str]:
        return {}

    found = {e.path: e for e in surface(probe)}
    assert found["/open"].authenticated is False
    assert found["/guarded"].authenticated is True
    assert found["/guarded"].roles == ("doctor",)


def test_the_inventory_follows_a_router_included_inside_another_router():
    """Prefixes and router-level guards live on the wrapper, not on the route; both must be read.

    Every route in this API is reached through two levels of inclusion, so an inventory
    that stopped at the first would report an empty surface and pass every test above.
    """
    from fastapi import APIRouter

    inner = APIRouter(prefix="/inner")

    @inner.get("/leaf")
    def _leaf() -> dict[str, str]:
        return {}

    outer = APIRouter(prefix="/outer", dependencies=[Depends(require_roles(Role.NURSE))])
    outer.include_router(inner)
    probe = FastAPI()
    probe.include_router(outer, prefix="/api")

    found = surface(probe)
    assert [(e.method, e.path) for e in found] == [("GET", "/api/outer/inner/leaf")]
    assert found[0].roles == ("nurse",)


def test_the_inventory_counts_the_websocket():
    assert ("WEBSOCKET", "/api/v1/queue/events") in {e.key for e in surface(app)}


def test_the_generator_reports_a_stale_table_without_writing_one(tmp_path, capsys):
    """`--check` is what CI runs, so it has to fail on a stale file rather than fix it."""
    from scripts.api_surface import main

    destination = tmp_path / "api-surface.md"
    assert main(["--check", "--out", str(destination)]) == 1
    assert not destination.exists()
    assert main(["--out", str(destination)]) == 0
    assert main(["--check", "--out", str(destination)]) == 0
    assert destination.read_text() == as_markdown(app)

"""Authentication, role-based access control, user provisioning and audit tests."""

import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.exceptions import PyJWKClientConnectionError
from sqlalchemy import select

from app.core.security import TokenVerifier, get_token_verifier
from app.main import app as fastapi_app
from app.models.audit import AuditEvent
from app.models.identity import Role, User, UserRole
from tests.conftest import TEST_AUDIENCE, TEST_ISSUER, bearer


def roles_of(db_session, user: User) -> set[str]:
    query = select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
    return set(db_session.scalars(query).all())


def test_me_requires_authentication(client):
    response = client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_returns_principal_and_provisions_user(client, db_session, make_token):
    token = make_token(roles=["doctor", "offline_access", "uma_authorization"], subject="kc-doctor")
    response = client.get("/api/v1/me", headers=bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert body["subject"] == "kc-doctor"
    assert body["roles"] == ["doctor"]  # Keycloak's built-in roles are filtered out
    user = db_session.scalar(select(User).where(User.external_subject == "kc-doctor"))
    assert user is not None and str(user.id) == body["user_id"]
    assert user.password_hash is None
    assert roles_of(db_session, user) == {"doctor"}


def test_roles_resynchronize_when_token_changes(client, db_session, make_token):
    client.get("/api/v1/me", headers=bearer(make_token(roles=["nurse", "doctor"], subject="kc-2")))
    client.get("/api/v1/me", headers=bearer(make_token(roles=["clinic_admin"], subject="kc-2")))
    users = db_session.scalars(select(User).where(User.external_subject == "kc-2")).all()
    assert len(users) == 1
    assert roles_of(db_session, users[0]) == {"clinic_admin"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"expires_in": -120},
        {"audience": "some-other-api"},
        {"issuer": "http://evil.test/realms/caresentinel"},
    ],
    ids=["expired", "wrong-audience", "wrong-issuer"],
)
def test_invalid_tokens_are_rejected(client, make_token, overrides):
    response = client.get("/api/v1/me", headers=bearer(make_token(roles=["doctor"], **overrides)))
    assert response.status_code == 401


def test_token_signed_by_another_key_is_rejected(client, make_token):
    forged = make_token(roles=["clinic_admin"], key=rsa.generate_private_key(public_exponent=65537, key_size=2048))
    assert client.get("/api/v1/me", headers=bearer(forged)).status_code == 401


def test_malformed_token_is_rejected(client):
    assert client.get("/api/v1/me", headers=bearer("not-a-jwt")).status_code == 401


def test_unreachable_identity_provider_returns_503(client, make_token):
    class Unreachable:
        def get_signing_key_from_jwt(self, token: str):
            raise PyJWKClientConnectionError("down")

    fastapi_app.dependency_overrides[get_token_verifier] = lambda: TokenVerifier(
        TEST_ISSUER, TEST_AUDIENCE, Unreachable()
    )
    assert client.get("/api/v1/me", headers=bearer(make_token(roles=["doctor"]))).status_code == 503


@pytest.mark.parametrize(
    ("roles", "expected"),
    [([], 403), (["patient"], 403), (["doctor"], 403), (["clinic_admin"], 200), (["public_health_analyst"], 200)],
)
def test_governance_endpoints_require_admin_or_analyst(client, make_token, roles, expected):
    for path in ("/api/v1/model-versions", "/api/v1/dataset-versions"):
        assert client.get(path, headers=bearer(make_token(roles=roles))).status_code == expected


def test_governance_endpoints_reject_anonymous(client):
    assert client.get("/api/v1/model-versions").status_code == 401


def test_public_endpoints_stay_anonymous(client):
    assert client.get("/api/v1/symptoms").status_code == 200


def test_authenticated_requests_are_audited(client, make_token, audit_events):
    response = client.get(
        "/api/v1/me", headers={**bearer(make_token(roles=["doctor"])), "X-Request-ID": "req-12345678"}
    )
    assert response.headers["X-Request-ID"] == "req-12345678"
    assert len(audit_events) == 1
    event = audit_events[0]
    assert event.action == "GET /api/v1/me"
    assert event.request_id == "req-12345678"
    assert str(event.actor_user_id) == response.json()["user_id"]
    assert event.details["status_code"] == 200
    assert event.details["roles"] == ["doctor"]


def test_denied_requests_are_audited(client, make_token, audit_events):
    client.get("/api/v1/model-versions", headers=bearer(make_token(roles=["patient"])))
    assert [e.details["status_code"] for e in audit_events] == [403]


def test_anonymous_requests_are_not_audited_and_get_request_ids(client, audit_events):
    response = client.get("/api/v1/symptoms", headers={"X-Request-ID": "bad id with spaces"})
    assert audit_events == []
    request_id = response.headers["X-Request-ID"]
    assert request_id != "bad id with spaces" and len(request_id) == 32


def test_audit_query_string_is_never_recorded(client, make_token, audit_events):
    client.get("/api/v1/symptoms?search=chest+pain", headers=bearer(make_token(roles=["patient"])))
    assert "chest" not in repr(audit_events[0])


def test_audit_failure_does_not_break_request(client, make_token):
    def broken_sink(record):
        raise RuntimeError("database down")

    fastapi_app.state.audit_sink = broken_sink
    assert client.get("/api/v1/me", headers=bearer(make_token(roles=["doctor"]))).status_code == 200


def test_audit_log_is_admin_only_and_lists_events(client, db_session, make_token, audit_events):
    doctor = client.get("/api/v1/me", headers=bearer(make_token(roles=["doctor"], subject="kc-doc"))).json()
    db_session.add(
        AuditEvent(
            actor_user_id=uuid.UUID(doctor["user_id"]),
            event_type="api.access",
            action="GET /api/v1/me",
            request_id="req-00000001",
            details_json={"status_code": 200},
        )
    )
    db_session.commit()

    assert client.get("/api/v1/audit-events", headers=bearer(make_token(roles=["doctor"]))).status_code == 403
    response = client.get("/api/v1/audit-events", headers=bearer(make_token(roles=["clinic_admin"], subject="kc-a")))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["actor_email"] == "kc-doc@example.com"
    assert body["items"][0]["status_code"] == 200


def test_first_login_claims_a_precreated_staff_user_with_verified_email(client, db_session, make_token):
    precreated = User(email="new.doctor@example.com", first_name="New", last_name="Doctor", is_verified=True)
    db_session.add(precreated)
    db_session.commit()
    token = make_token(roles=["doctor"], subject="kc-new", email="New.Doctor@example.com")
    body = client.get("/api/v1/me", headers=bearer(token)).json()
    assert body["user_id"] == str(precreated.id)
    db_session.refresh(precreated)
    assert precreated.external_subject == "kc-new"


def test_unverified_or_duplicate_emails_never_take_over_or_crash(client, db_session, make_token):
    precreated = User(email="shared@example.com", first_name="Pre", last_name="Created", is_verified=True)
    db_session.add(precreated)
    db_session.commit()
    unverified = make_token(
        roles=["patient"], subject="kc-unverified", email="shared@example.com", email_verified=False
    )
    response = client.get("/api/v1/me", headers=bearer(unverified))
    assert response.status_code == 200
    assert response.json()["user_id"] != str(precreated.id)
    db_session.refresh(precreated)
    assert precreated.external_subject is None
    newcomer = db_session.scalar(select(User).where(User.external_subject == "kc-unverified"))
    assert newcomer.email is None  # the address belongs to another account

    # An existing user whose identity-provider email changes to a taken address keeps their own.
    client.get("/api/v1/me", headers=bearer(make_token(roles=["patient"], subject="kc-mover")))
    moved = make_token(roles=["patient"], subject="kc-mover", email="shared@example.com")
    assert client.get("/api/v1/me", headers=bearer(moved)).status_code == 200
    mover = db_session.scalar(select(User).where(User.external_subject == "kc-mover"))
    db_session.refresh(mover)
    assert mover.email == "kc-mover@example.com"

"""Transaction-isolated SQLite test database fixtures."""

import os
import shutil
import tempfile

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["CORS_ORIGINS"] = "[]"
# No language model is installed in CI, and a test must never depend on one being installed here:
# the stub answers every call deterministically.
os.environ["LLM_BACKEND"] = "stub"
# Tests train their own baseline model instead of relying on a local build artifact.
os.environ["BASELINE_MODEL_PATH"] = os.path.join(tempfile.mkdtemp(prefix="caresentinel-model-"), "baseline-svc.pkl")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401, E402
from app.db.base import Base
from app.db.session import get_db
from app.main import app as fastapi_app

pytest_plugins = ["tests.clinic_support"]


@pytest.fixture(scope="session", autouse=True)
def baseline_model():
    from app.core.config import get_settings
    from app.ml.artifacts import load_model
    from app.ml.training import save_model, train_baseline

    settings = get_settings()
    save_model(train_baseline(settings.SYMPTOM_DATA_DIR).model, settings.BASELINE_MODEL_PATH)
    load_model.cache_clear()
    yield settings.BASELINE_MODEL_PATH
    shutil.rmtree(settings.BASELINE_MODEL_PATH.parent, ignore_errors=True)


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db_session(session_factory):
    with session_factory() as session:
        yield session
        session.rollback()


@pytest.fixture
def client(db_session):
    def override_db():
        yield db_session

    fastapi_app.dependency_overrides[get_db] = override_db
    # Rate-limit counters live on the application, which is built once for the whole session.
    # Without this, a test's allowance is whatever the tests before it left of it, and the order
    # they run in is random.
    for limiter in fastapi_app.state.rate_limits.values():
        limiter.reset()
    with TestClient(fastapi_app) as test_client:
        yield test_client
    fastapi_app.dependency_overrides.pop(get_db, None)


# --- Authentication fixtures -------------------------------------------------
# Tokens are signed with a throwaway RSA key so the full validation path
# (signature, issuer, audience, expiry, roles) runs exactly as in production.

import time  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from app.core.security import TokenVerifier, get_token_verifier  # noqa: E402

TEST_ISSUER = "http://keycloak.test/realms/caresentinel"
TEST_AUDIENCE = "caresentinel-api"


@dataclass
class _Key:
    key: object


class StaticKeys:
    def __init__(self, public_key: object) -> None:
        self.public_key = public_key

    def get_signing_key_from_jwt(self, token: str) -> _Key:
        return _Key(self.public_key)


@pytest.fixture(scope="session")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def make_token(rsa_key):
    def factory(
        roles: list[str] | None = None,
        subject: str = "user-1",
        issuer: str = TEST_ISSUER,
        audience: str = TEST_AUDIENCE,
        expires_in: int = 300,
        key: object | None = None,
        **claims: object,
    ) -> str:
        now = int(time.time())
        payload = {
            "sub": subject,
            "iss": issuer,
            "aud": audience,
            "iat": now,
            "exp": now + expires_in,
            "preferred_username": "demo.user",
            "email": f"{subject}@example.com",
            "email_verified": True,
            "given_name": "Demo",
            "family_name": "User",
            "realm_access": {"roles": roles or []},
            **claims,
        }
        return jwt.encode(payload, key or rsa_key, algorithm="RS256")

    return factory


@pytest.fixture(autouse=True)
def auth_overrides(rsa_key):
    verifier = TokenVerifier(TEST_ISSUER, TEST_AUDIENCE, StaticKeys(rsa_key.public_key()))
    fastapi_app.dependency_overrides[get_token_verifier] = lambda: verifier
    yield verifier
    fastapi_app.dependency_overrides.pop(get_token_verifier, None)


@pytest.fixture(autouse=True)
def audit_events():
    events: list = []
    previous = fastapi_app.state.audit_sink
    fastapi_app.state.audit_sink = events.append
    yield events
    fastapi_app.state.audit_sink = previous


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}

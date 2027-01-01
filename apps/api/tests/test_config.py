"""Settings parsing and validation tests."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_settings_load_environment(monkeypatch):
    monkeypatch.setenv("APP_NAME", "Test API")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000, https://example.test")
    settings = Settings(_env_file=None)
    assert settings.APP_NAME == "Test API"
    assert settings.CORS_ORIGINS == ["http://localhost:3000", "https://example.test"]


def test_invalid_database_url_is_rejected():
    with pytest.raises(ValidationError):
        Settings(DATABASE_URL="mysql://user:password@localhost/database", _env_file=None)


def test_the_pool_leaves_room_for_every_in_flight_request_s_audit_write():
    """A request in flight needs two connections, so the overflow carries the audit writes.

    E4 found this by running out: the pool's own size covers the request sessions, and the
    audit event the middleware writes is opened while the request's session is still held.
    """
    settings = Settings(DATABASE_POOL_SIZE=20, DATABASE_MAX_OVERFLOW=20, _env_file=None)
    assert settings.DATABASE_MAX_OVERFLOW >= settings.DATABASE_POOL_SIZE


def test_an_overflow_smaller_than_the_pool_is_refused_with_the_reason():
    with pytest.raises(ValidationError) as refused:
        Settings(DATABASE_POOL_SIZE=20, DATABASE_MAX_OVERFLOW=5, _env_file=None)
    assert "DATABASE_MAX_OVERFLOW must be at least DATABASE_POOL_SIZE" in str(refused.value)


def test_the_defaults_already_satisfy_that_invariant():
    settings = Settings(_env_file=None)
    assert settings.DATABASE_MAX_OVERFLOW >= settings.DATABASE_POOL_SIZE
    assert settings.DATABASE_POOL_TIMEOUT_SECONDS > 0

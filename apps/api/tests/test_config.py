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

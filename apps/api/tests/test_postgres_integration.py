"""Opt-in PostgreSQL integration safety checks."""

import os

import pytest
from sqlalchemy.engine import make_url


def postgres_test_url() -> str:
    value = os.getenv("TEST_DATABASE_URL", "")
    if not value:
        pytest.skip("TEST_DATABASE_URL is not configured")
    url = make_url(value)
    if url.get_backend_name() != "postgresql" or "test" not in (url.database or "").lower():
        pytest.fail(
            "Refusing destructive integration tests: TEST_DATABASE_URL must be PostgreSQL and name a test database"
        )
    return value


@pytest.mark.postgres
def test_postgres_database_is_explicitly_isolated():
    assert "test" in (make_url(postgres_test_url()).database or "").lower()

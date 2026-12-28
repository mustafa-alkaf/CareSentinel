"""Request correlation, structured logging and tracing configuration tests."""

import json
import logging
import uuid

from fastapi import FastAPI
from sqlalchemy import create_engine

from app.core.config import Settings
from app.core.logging import JsonFormatter, request_id_var
from app.core.telemetry import configure_tracing
from tests.conftest import bearer


def test_tracing_is_off_without_endpoint():
    settings = Settings(OTEL_EXPORTER_OTLP_ENDPOINT=None)
    assert configure_tracing(FastAPI(), settings, create_engine("sqlite://")) is False


def test_tracing_turns_on_with_endpoint(monkeypatch):
    # Stub the instrumentors: they patch libraries globally and would trace every later test.
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    calls: list[str] = []
    monkeypatch.setattr(FastAPIInstrumentor, "instrument_app", lambda *a, **k: calls.append("fastapi"))
    monkeypatch.setattr(SQLAlchemyInstrumentor, "instrument", lambda *a, **k: calls.append("sqlalchemy"))
    settings = Settings(OTEL_EXPORTER_OTLP_ENDPOINT="http://localhost:4318")
    assert configure_tracing(FastAPI(), settings, create_engine("sqlite://")) is True
    assert calls == ["fastapi", "sqlalchemy"]


def test_audit_uses_route_template_not_concrete_ids(client, make_token, audit_events):
    missing = uuid.uuid4()
    client.get(f"/api/v1/assessments/{missing}", headers=bearer(make_token(roles=["patient"])))
    assert audit_events[0].action == "GET /api/v1/assessments/{assessment_id}"
    assert str(missing) not in audit_events[0].action


def test_json_logs_include_request_id_and_extra_fields():
    token = request_id_var.set("req-abcdef12")
    try:
        record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", None, None)
        record.status_code = 200
        payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert payload == {
        "level": "INFO",
        "logger": "t",
        "message": "hello",
        "request_id": "req-abcdef12",
        "status_code": 200,
    }

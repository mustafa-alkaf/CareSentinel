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


# --- What /platform says the installation can do -------------------------------------------


def test_every_router_tag_names_a_module():
    """A router added without saying what module it belongs to fails here, not silently.

    The list this replaces was written in Phase 1 and never touched: by Phase 5 it advertised six
    modules and omitted the clinical record, the laboratory, the assistant and the whole
    population-health pillar.
    """
    from app.api.modules import unmapped_tags
    from app.main import app

    assert unmapped_tags(app) == set()


def test_the_reported_modules_include_what_was_built_after_phase_one(client):
    response = client.get("/api/v1/platform")
    assert response.status_code == 200
    modules = set(response.json()["enabled_modules"])
    assert {
        "foundation",
        "clinical_knowledge",
        "symptom_assessment",
        "patients",
        "scheduling",
        "queue",
        "clinical_record",
        "laboratory",
        "ai_assistant",
        "population_health",
        "audit_trail",
    } <= modules


def test_the_modules_are_derived_from_the_application_and_not_a_literal():
    """Remove a router and the module stops being advertised; that is the property being bought."""
    from fastapi import APIRouter, FastAPI

    from app.api.modules import enabled_modules

    bare = FastAPI()
    assert enabled_modules(bare) == []

    router = APIRouter(tags=["population health"])

    @router.get("/counts")
    def counts() -> dict[str, str]:
        return {}

    bare.include_router(router)
    assert enabled_modules(bare) == ["population_health"]

"""Optional OpenTelemetry tracing, exported over OTLP/HTTP (e.g. to Jaeger)."""

import logging

from fastapi import FastAPI
from sqlalchemy.engine import Engine

from app.core.config import Settings

logger = logging.getLogger(__name__)


def configure_tracing(app: FastAPI, settings: Settings, engine: Engine) -> bool:
    """Instrument FastAPI and SQLAlchemy when an OTLP endpoint is configured. Returns whether tracing is on."""
    if not settings.OTEL_EXPORTER_OTLP_ENDPOINT:
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": settings.OTEL_SERVICE_NAME}))
    endpoint = f"{settings.OTEL_EXPORTER_OTLP_ENDPOINT.rstrip('/')}/v1/traces"
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls="health")
    SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)
    logger.info("tracing_enabled", extra={"otlp_endpoint": endpoint})
    return True

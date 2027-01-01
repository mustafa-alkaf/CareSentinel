"""FastAPI application entry point."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.deps import build_rate_limits
from app.api.router import api_router, realtime_router
from app.core.config import get_settings
from app.core.headers import install_security_headers
from app.core.logging import configure_logging
from app.core.middleware import install_request_middleware
from app.core.telemetry import configure_tracing
from app.db.session import engine
from app.knowledge.corpus import get_corpus
from app.llm.gateway import get_gateway
from app.schemas.health import RootResponse
from app.services.condition_urgency import get_urgency_map
from app.services.formulary import get_formulary
from app.services.lab_catalogue import get_catalogue
from app.services.notifications import queue_notifier
from app.services.syndromes import get_syndromes
from app.services.triage_rules import get_ruleset

settings = get_settings()
configure_logging(settings.LOG_LEVEL)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    queue_notifier.bind(asyncio.get_running_loop())
    # Every endpoint is a synchronous function, so Starlette runs it in a worker thread, and each
    # one holds a database connection for the whole request. Starlette allows 40 such threads by
    # default and the pool holds fewer, so past a certain load requests queued for a connection
    # and failed on a pool timeout instead of queueing for a thread and being served late — which
    # is what E4 measured at four times the realistic load. Setting the two from one number makes
    # that impossible: the queue forms in front of the threads, where waiting is cheap and fair.
    anyio.to_thread.current_default_thread_limiter().total_tokens = settings.DATABASE_POOL_SIZE
    # Fail fast: prescribing, result flagging and the red-flag rules must never run with
    # broken clinical data.
    formulary, catalogue, red_flags = get_formulary(), get_catalogue(), get_ruleset()
    urgency = get_urgency_map()
    # The same reason: a syndrome naming a symptom nobody records counts nobody, and a quiet
    # surveillance screen looks the same whether the week was quiet or the file was wrong.
    syndromes = get_syndromes()
    # Asked once, here, rather than on the first request: with LLM_BACKEND=auto this is where the
    # decision between a local model and the offline fallback is made, and it belongs in the log
    # that says what this process is running.
    assistant = get_gateway().health()
    # Assembling it here also fails fast on reference data the corpus cannot be built from, and
    # puts the version an answer would cite in the log beside the data it was built from. Whether
    # that corpus has been *embedded* needs the database, and `/assistant/status` reports it.
    corpus = get_corpus()
    logger.info(
        "application_started",
        extra={
            "environment": settings.APP_ENV,
            "formulary": formulary.version,
            "lab_catalogue": catalogue.version,
            "red_flag_rules": red_flags.version,
            "condition_urgency": urgency.version,
            "syndromes": syndromes.version,
            "llm_backend": assistant.backend,
            "llm_models": list(assistant.models),
            "llm_missing_models": list(assistant.missing),
            "knowledge_corpus": corpus.version,
            "knowledge_passages": len(corpus.passages),
        },
    )
    yield
    logger.info("application_stopped")


app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.APP_DEBUG,
    version=__version__,
    lifespan=lifespan,
    # A page that loads Swagger UI from a CDN is a reasonable thing for a research preview to
    # serve and an unreasonable one for a deployment, so it can be turned off without removing
    # the schema that generates clients.
    docs_url="/docs" if settings.API_DOCS_ENABLED else None,
    redoc_url="/redoc" if settings.API_DOCS_ENABLED else None,
)
install_request_middleware(app)
# Added after the request middleware, so it runs outside it: every reply gets the headers,
# including one produced by an exception the handlers below never saw.
install_security_headers(app, settings)
# One set of counters per process, reachable from the dependency through `request.app`, so a
# test can build an application with its own and not inherit another test's history.
app.state.rate_limits = build_rate_limits(settings)
if settings.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Emergency-Access"],
    )
app.include_router(api_router, prefix=settings.API_V1_PREFIX)
app.include_router(realtime_router, prefix=settings.API_V1_PREFIX)
configure_tracing(app, settings, engine)


@app.get("/", response_model=RootResponse, tags=["service"])
def root() -> RootResponse:
    """Describe the API and point clients to its interactive documentation."""
    return RootResponse(service=settings.APP_NAME, version=__version__, docs="/docs")

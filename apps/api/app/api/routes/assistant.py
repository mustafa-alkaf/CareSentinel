"""The AI assistant's own state: is a model answering, and how has it been behaving?

Every screen that shows an AI answer has to say where the answer came from, which means it has to
be able to ask. This is where it asks.
"""

from fastapi import APIRouter

from app.api.deps import CurrentPrincipal, DbSession, LlmGateway
from app.core.security import Role
from app.llm.recording import task_stats
from app.schemas.assistant import AssistantStatus, TaskStatsRead

router = APIRouter(prefix="/assistant", tags=["assistant"])

AVAILABLE_NOTICE = "Answers are drafted by a local model and must be checked before use."
UNAVAILABLE_NOTICE = (
    "No local language model is installed, so the assistant is answering from fixed templates "
    "rather than generating anything. Install one to enable the AI features."
)


@router.get("/status", response_model=AssistantStatus)
def status(gateway: LlmGateway, principal: CurrentPrincipal, db: DbSession) -> AssistantStatus:
    """Whether a model is answering, and — for clinic administrators — how recent calls have gone."""
    health = gateway.health()
    available = health.reachable and not health.missing and health.backend != "stub"
    recent: list[TaskStatsRead] = []
    if principal.has_any_role(Role.CLINIC_ADMIN):
        recent = [
            TaskStatsRead(
                task=stats.task,
                calls=stats.calls,
                failures=stats.failures,
                failure_rate=round(stats.failure_rate, 3),
                median_ms=round(stats.median_ms, 1),
                slowest_ms=round(stats.slowest_ms, 1),
                models=list(stats.models),
                stubbed=stats.stubbed,
            )
            for stats in task_stats(db)
        ]
    return AssistantStatus(
        available=available,
        backend=health.backend,
        default_model=gateway.models.default,
        embedding_model=gateway.models.embedding,
        installed_models=list(health.models),
        missing_models=list(health.missing),
        notice=AVAILABLE_NOTICE if available else UNAVAILABLE_NOTICE,
        detail=health.detail,
        recent=recent,
    )

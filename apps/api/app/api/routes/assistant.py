"""The AI assistant's own state: is a model answering, and how has it been behaving?

Every screen that shows an AI answer has to say where the answer came from, which means it has to
be able to ask. This is where it asks.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status

from app.api.deps import CurrentPrincipal, DbSession, LlmGateway, require_roles
from app.core.security import Role
from app.knowledge.answering import answer_from_corpus
from app.knowledge.index import Retrieved, embedding_identity, index_status, search_knowledge
from app.llm.recording import task_stats
from app.schemas.assistant import AssistantStatus, KnowledgeIndexRead, TaskStatsRead
from app.schemas.knowledge import (
    GroundedAnswerRead,
    KnowledgeQuestion,
    KnowledgeSearchRead,
    PassageRead,
    RetrievedRead,
)

router = APIRouter(prefix="/assistant", tags=["assistant"])

AVAILABLE_NOTICE = "Answers are drafted by a local model and must be checked before use."
UNAVAILABLE_NOTICE = (
    "No local language model is installed, so the assistant is answering from fixed templates "
    "rather than generating anything. Install one to enable the AI features."
)
STUBBED_INDEX_NOTICE = (
    "These passages were found by word overlap, not by meaning: no embedding model is installed. "
    "Every passage shown is still the real reference entry it cites."
)
STALE_INDEX_NOTICE = (
    "The reference data has changed since this index was built, so a recently edited entry may be "
    "missing or out of date. Rebuild it with `make knowledge`."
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
    stored = index_status(db, embedding_model=embedding_identity(gateway))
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
        knowledge=KnowledgeIndexRead(
            built=stored.built,
            stale=stored.stale,
            chunks=stored.chunks,
            corpus_version=stored.corpus_version,
            embedding_model=stored.embedding_model,
            embedding_backend=stored.embedding_backend,
            dimensions=stored.dimensions,
        ),
    )


@router.get(
    "/knowledge/search",
    response_model=KnowledgeSearchRead,
    dependencies=[Depends(require_roles(Role.DOCTOR, Role.NURSE))],
)
def search(
    db: DbSession,
    gateway: LlmGateway,
    q: str = Query(min_length=2, max_length=400, description="What to look for"),
    limit: int = Query(6, ge=1, le=20),
    kind: list[str] | None = Query(None, description="Restrict to these passage kinds"),
) -> KnowledgeSearchRead:
    """Search the reference corpus, and say how each passage was found.

    This is the retrieval step on its own, with no model writing over the top of it: a clinician
    can see exactly what the assistant would be given before trusting what it says about it. It is
    also what the grounding experiment measures, which is why it reports both scores and the
    embedding model rather than a single opaque relevance number.
    """
    try:
        found = search_knowledge(db, gateway, q, limit=limit, kinds=kind)
    except LookupError as error:
        # Nothing indexed is an operational fault, not an empty result. Saying "no passages match"
        # here would tell a clinician the corpus has nothing on a subject it may cover fully.
        raise HTTPException(status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    stored = index_status(db, embedding_model=found.embedding_model)
    notices = [
        notice
        for notice, applies in (
            (STUBBED_INDEX_NOTICE, found.embedding_backend == "stub"),
            (STALE_INDEX_NOTICE, stored.stale),
        )
        if applies
    ]
    return KnowledgeSearchRead(
        query=found.query,
        results=[_retrieved_read(item) for item in found.results],
        grounded=found.grounded,
        corpus_version=found.corpus_version,
        embedding_model=found.embedding_model,
        embedding_backend=found.embedding_backend,
        searched=found.searched,
        duration_ms=round(found.duration_ms, 1),
        notice=" ".join(notices),
    )


@router.post(
    "/knowledge/ask",
    response_model=GroundedAnswerRead,
    dependencies=[Depends(require_roles(Role.DOCTOR, Role.NURSE))],
)
def ask(payload: KnowledgeQuestion, db: DbSession, gateway: LlmGateway) -> GroundedAnswerRead:
    """Answer a reference question from the corpus, with the passages it rests on.

    The answer is never returned alone. Whether it was answered or refused, the passages retrieved
    for the question come back with it, because an answer without them is a clinical assertion from
    an unnamed source and a refusal without them throws away the entries the question did match.
    """
    try:
        grounded = answer_from_corpus(db, gateway, payload.question, kinds=payload.kind)
    except LookupError as error:
        raise HTTPException(status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    return GroundedAnswerRead(
        question=grounded.question,
        answer=grounded.answer,
        answered=grounded.answered,
        refusal=grounded.refusal.value if grounded.refusal else None,
        citations=[_retrieved_read(item) for item in grounded.citations],
        shown=[_retrieved_read(item) for item in grounded.shown],
        unsupported_numbers=list(grounded.unsupported_numbers),
        support=round(grounded.support, 3),
        needs_review=grounded.needs_review,
        warnings=list(grounded.warnings),
        corpus_version=grounded.corpus_version,
        embedding_model=grounded.embedding_model,
        backend=grounded.backend,
        model=grounded.model,
        duration_ms=round(grounded.duration_ms, 1),
    )


def _retrieved_read(item: Retrieved) -> RetrievedRead:
    """One retrieved passage, with its citation and both the scores that found it."""
    return RetrievedRead(
        passage=PassageRead(
            reference=item.passage.reference,
            kind=item.passage.kind,
            title=item.passage.title,
            body=item.passage.body,
            citation=item.passage.citation,
            path=item.passage.path,
            source_version=item.passage.source_version,
            origin=item.passage.origin,
            tags=list(item.passage.tags),
        ),
        score=round(item.score, 6),
        cosine=round(item.cosine, 4),
        bm25=round(item.bm25, 3),
        vector_rank=item.vector_rank,
        lexical_rank=item.lexical_rank,
        matched_terms=list(item.matched_terms),
    )

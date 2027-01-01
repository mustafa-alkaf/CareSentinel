"""What the clinic is told about the AI assistant's state."""

from pydantic import BaseModel


class TaskStatsRead(BaseModel):
    """Recent behaviour of one kind of call. Administrators see these; everyone else does not."""

    task: str
    calls: int
    failures: int
    failure_rate: float
    median_ms: float
    slowest_ms: float
    models: list[str]
    # How many of those answers came from the offline fallback rather than a model.
    stubbed: int


class KnowledgeIndexRead(BaseModel):
    """Whether the reference corpus has been embedded, and whether it is still current.

    `stale` is the one a clinic needs: an index built before the last change to the formulary will
    answer, and will answer out of date, which is worse than not answering.
    """

    built: bool
    stale: bool
    chunks: int
    corpus_version: str
    embedding_model: str
    embedding_backend: str
    dimensions: int


class AssistantStatus(BaseModel):
    """Whether the assistant has a model behind it, and what it is.

    `available` is the question every screen asks: with no model installed the assistant still
    answers, from deterministic templates, and a clinician has to be able to see which they are
    looking at. `notice` is the sentence to show them.
    """

    available: bool
    backend: str
    default_model: str
    embedding_model: str
    installed_models: list[str]
    missing_models: list[str]
    notice: str
    detail: str = ""
    recent: list[TaskStatsRead] = []
    knowledge: KnowledgeIndexRead | None = None

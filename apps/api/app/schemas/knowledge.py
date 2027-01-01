"""What a knowledge search returns to a clinician, citations included."""

from pydantic import BaseModel, Field


class PassageRead(BaseModel):
    """One retrieved passage, with everything needed to check it."""

    reference: str
    kind: str
    title: str
    body: str
    #: The sentence shown beside an answer: title, file, version, and the guidance behind it.
    citation: str
    path: str
    source_version: str
    origin: str = ""
    tags: list[str] = []


class RetrievedRead(BaseModel):
    """A passage and why the search returned it.

    Both scores are reported, not just the combined one. A clinician who searched for a drug name
    and got a lexical hit is looking at a different kind of match than one whose question matched
    a passage by meaning, and the difference is worth being able to see.
    """

    passage: PassageRead
    score: float
    cosine: float
    bm25: float
    vector_rank: int | None = None
    lexical_rank: int | None = None
    matched_terms: list[str] = []


class KnowledgeSearchRead(BaseModel):
    """A whole search: what was found, out of what, by which model."""

    query: str
    results: list[RetrievedRead]
    #: False when the corpus had nothing above the relevance floor — the honest "no answer here".
    grounded: bool
    corpus_version: str
    embedding_model: str
    #: `stub` means no embedding model was installed and the vector half of the search was word
    #: overlap. Any screen showing these results has to show this too.
    embedding_backend: str
    searched: int = Field(description="How many passages were ranked")
    duration_ms: float
    notice: str = ""

"""What a knowledge search returns to a clinician, citations included."""

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # a read model must not pull the retrieval code into every import of it
    from app.knowledge.index import Retrieved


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


class GroundedAnswerRead(BaseModel):
    """An answer from the corpus, with everything needed to judge it.

    The passages are always present, answered or refused. An answer without them would be a
    clinical assertion from an unnamed source, and a refusal without them would throw away the
    reference entries the question did match.
    """

    question: str
    answer: str
    #: False when no answer was given; `refusal` then says which check stopped it.
    answered: bool
    refusal: str | None = None
    #: The passages the answer cites, in the order it cited them.
    citations: list[RetrievedRead] = []
    #: Everything retrieval offered the model, cited or not.
    shown: list[RetrievedRead] = []
    #: Numbers in the answer that appear in none of the passages it cites.
    unsupported_numbers: list[str] = []
    #: Share of the answer's own wording found in its cited passages, 0 to 1.
    support: float
    #: True when there is a reason to read the passages before trusting the answer.
    needs_review: bool
    #: Sentences to show beside the answer. Never empty when `needs_review` is true.
    warnings: list[str] = []
    corpus_version: str
    embedding_model: str
    #: `stub` means no language model wrote this answer.
    backend: str
    model: str
    duration_ms: float


class KnowledgeQuestion(BaseModel):
    """A reference question for the assistant."""

    question: str = Field(min_length=3, max_length=400)
    #: Restrict the passages considered to these kinds, e.g. `["drug", "interaction"]`.
    kind: list[str] | None = None


def retrieved_read(item: "Retrieved") -> RetrievedRead:
    """One retrieved passage, with its citation and both the scores that found it.

    Here rather than in a route because two routes return retrieved passages — the reference
    assistant and the clinician copilot — and a passage has to read identically in both.
    """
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

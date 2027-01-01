"""Embedding the corpus, and searching it.

Retrieval here is **hybrid and exact**. Two signals run over the same passages:

- **Vector similarity**, the cosine between the query's embedding and the passage's. It is the
  signal that can connect "my chest feels tight" to a passage about chest pain — when a real
  embedding model is installed. The offline fallback's vectors are hashed word counts, which tell
  BM25 nothing it does not already know and add hash collisions on top, so an offline index
  proposes no passages of its own; every result says which model found it either way.
- **BM25**, the standard lexical score. It is the signal that finds `ciprofloxacin` when a
  clinician types `ciprofloxacin`. On a corpus of drug names, analyte names and rule names that
  matters more than it does on prose, and no embedding model is better at it.

The two are combined by reciprocal rank fusion: each result's score is the sum of `1 / (k + rank)`
over the lists it appears in. RRF needs no tuning and no score normalisation between two signals
measured on different scales, which is exactly the property wanted in a system whose embedding
model changes depending on what is installed.

**Exact, not approximate.** The ranking runs over every passage, in the application, on both
database engines — see ADR 0015. The corpus is a few hundred passages of the clinic's own
reference data; an approximate index would add a second source of disagreement between what the
experiment measured and what the clinic sees, and buy nothing at this size. The vectors live in a
pgvector column and PostgreSQL can order by `<=>` directly, which a test checks agrees with the
ranking here; that is the path out when the corpus outgrows memory.
"""

import logging
import re
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from math import log, sqrt

from sqlalchemy import delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.knowledge.corpus import Corpus, Passage, build_corpus
from app.llm.gateway import Gateway
from app.models.governance import DatasetVersion
from app.models.knowledge import KnowledgeChunk

logger = logging.getLogger(__name__)

__all__ = [
    "IndexBuild",
    "IndexStatus",
    "KnowledgeIndex",
    "Retrieved",
    "SearchResult",
    "build_index",
    "embedding_identity",
    "index_status",
    "load_index",
    "search_knowledge",
]

#: The name this corpus is registered under in `dataset_versions`, so an answer can be traced to
#: the exact corpus build the way a prediction is traced to a model version.
DATASET_NAME = "knowledge-corpus"

#: How many texts are embedded in one call. Ollama handles a batch far larger than this, but a
#: smaller batch means a failure halfway through loses less work and progress is visible.
BATCH_SIZE = 32

#: Reciprocal rank fusion's constant. 60 is the value from the original paper and is not tuned
#: here: tuning it on the same questions the grounding experiment uses would be cheating.
RRF_K = 60

#: A passage below this cosine is not a vector candidate, so a query with nothing in common with
#: the corpus returns nothing rather than the nearest of 286 unrelated passages. Returning nothing
#: is what lets the assistant say it does not know, and it is the one answer a guardrail cannot
#: recover if retrieval never gives it. The right value depends on the embedding model — a model
#: whose unrelated pairs sit around 0.5 needs a higher floor than one centred near 0 — so it is
#: settable, and E2 calibrates it against the question set.
MIN_COSINE = 0.35

#: How many candidates each signal contributes before fusion.
CANDIDATES_PER_SIGNAL = 24

#: How much a word in a passage's title counts for, against the same word in its body. A title
#: here is an entry name — `Ciprofloxacin`, `Urea and electrolytes (U&E)` — so a query term in the
#: title usually means the query is *about* that entry, which BM25 on undifferentiated text cannot
#: see: it ranked two drug classes that mention ciprofloxacin above ciprofloxacin's own entry.
TITLE_WEIGHT = 3

_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")


def embedding_identity(gateway: Gateway) -> str:
    """The name an index built through this gateway is stored and found under.

    Not simply the configured model name. The offline fallback produces hashed word vectors that
    have nothing to do with whichever model is configured but absent, so its index is stored under
    `stub`: install the model later and the real index is built beside it, under its own name,
    rather than the offline vectors being mistaken for it. Costs no call — the backend is already
    chosen by the time a gateway exists.
    """
    return "stub" if gateway.backend.name == "stub" else gateway.models.embedding


# Words carrying no retrieval signal in this corpus. Deliberately short: a stop list that removed
# "not" or "no" would make a query about a contraindication match its opposite.
_STOP_WORDS = frozenset(
    """a an and are as at be been by for from has have how in into is it its of on or that the
    this to was were what when where which who will with""".split()
)


def terms(text: str) -> list[str]:
    """The words a lexical score is computed over. Lowercased, de-hyphenated at the edges."""
    return [word for word in _WORD.findall(text.lower()) if word not in _STOP_WORDS and len(word) > 1]


@dataclass(frozen=True, slots=True)
class Retrieved:
    """One passage the search found, with both scores that found it."""

    passage: Passage
    #: Fused score. Comparable within one result set and nowhere else.
    score: float
    cosine: float
    bm25: float
    #: Rank in each signal's own list, 1-based; None when that signal did not return it.
    vector_rank: int | None
    lexical_rank: int | None
    #: Query words this passage actually contains — what makes a lexical hit explainable.
    matched_terms: tuple[str, ...]

    @property
    def reference(self) -> str:
        return self.passage.reference

    @property
    def citation(self) -> str:
        return self.passage.citation


@dataclass(frozen=True, slots=True)
class SearchResult:
    """What a search returns, including what it could not do."""

    query: str
    results: tuple[Retrieved, ...]
    corpus_version: str
    embedding_model: str
    #: `stub` means no embedding model was installed and the vector signal is word overlap.
    embedding_backend: str
    searched: int
    duration_ms: float

    @property
    def grounded(self) -> bool:
        """Did the corpus have anything to say? A grounded answer requires this to be true."""
        return bool(self.results)

    @property
    def references(self) -> tuple[str, ...]:
        return tuple(item.reference for item in self.results)


@dataclass(frozen=True, slots=True)
class IndexBuild:
    """What a build did, in the terms a rebuild should be judged on."""

    corpus_version: str
    embedding_model: str
    embedding_backend: str
    dimensions: int
    #: Passages embedded and written this run.
    written: int
    #: Passages already present with the same content, so not embedded again.
    unchanged: int
    #: Rows deleted because they belonged to an older corpus version under the same model.
    pruned: int
    duration_ms: float

    @property
    def total(self) -> int:
        return self.written + self.unchanged


@dataclass(frozen=True, slots=True)
class IndexStatus:
    """Whether there is an index to search, and what built it."""

    built: bool
    corpus_version: str
    chunks: int
    embedding_model: str
    embedding_backend: str
    dimensions: int
    #: Set when an index exists but was built from a different corpus version than the code now
    #: produces — the signal that `make knowledge` needs running.
    stale: bool = False


# --- Building ------------------------------------------------------------------------------


def build_index(
    db: Session,
    gateway: Gateway,
    *,
    corpus: Corpus | None = None,
    batch_size: int = BATCH_SIZE,
    prune: bool = True,
) -> IndexBuild:
    """Embed every passage that is not already stored, and record the build.

    Idempotent: running it twice over an unchanged corpus embeds nothing the second time, because
    a chunk is matched by corpus version, reference and the hash of the text that was embedded.
    The session is flushed but not committed — the caller decides.
    """
    started = time.perf_counter()
    built = corpus or build_corpus()
    version = built.version

    # One probe call, so the dimensions are known before anything is written and a misconfigured
    # model fails before half an index exists.
    probe = gateway.embed(["caresentinel knowledge index"])
    model, backend, dimensions = embedding_identity(gateway), probe.backend, probe.dimensions

    stored = {
        reference: digest
        for reference, digest in db.execute(
            select(KnowledgeChunk.reference, KnowledgeChunk.content_sha256).where(
                KnowledgeChunk.corpus_version == version, KnowledgeChunk.embedding_model == model
            )
        ).all()
    }
    pending = [passage for passage in built.passages if stored.get(passage.reference) != passage.sha256]
    unchanged = len(built.passages) - len(pending)

    # A passage whose text changed keeps its reference, so the stale row has to go before the new
    # one can be written: the unique constraint is on (version, reference, model).
    changed = [passage.reference for passage in pending if passage.reference in stored]
    if changed:
        db.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.corpus_version == version,
                KnowledgeChunk.embedding_model == model,
                KnowledgeChunk.reference.in_(changed),
            )
        )

    written = 0
    for start in range(0, len(pending), batch_size):
        batch = pending[start : start + batch_size]
        vectors = gateway.embed([passage.text for passage in batch])
        if (vectors.dimensions, vectors.backend) != (dimensions, backend):
            # The model behind the gateway changed mid-build — a `ollama pull` of a different
            # model, say. Half an index under two models would rank nonsense, so stop before
            # writing any more of it.
            raise RuntimeError(
                f"the embedding model changed during the build: {backend}/{dimensions}d "
                f"became {vectors.backend}/{vectors.dimensions}d"
            )
        for passage, vector in zip(batch, vectors.vectors, strict=True):
            db.add(
                KnowledgeChunk(
                    corpus_version=version,
                    reference=passage.reference,
                    kind=passage.kind,
                    source_id=passage.source_id,
                    title=passage.title,
                    body=passage.body,
                    path=passage.path,
                    source_version=passage.source_version,
                    origin=passage.origin,
                    tags_json=list(passage.tags),
                    content_sha256=passage.sha256,
                    embedding_model=model,
                    embedding_backend=vectors.backend,
                    dimensions=vectors.dimensions,
                    embedding=vector,
                )
            )
        written += len(batch)
        db.flush()

    pruned = 0
    if prune:
        stale = db.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.embedding_model == model, KnowledgeChunk.corpus_version != version
            )
        )
        pruned = int(stale.rowcount or 0) if isinstance(stale, CursorResult) else 0

    _register_dataset_version(db, built, model=model, backend=backend, dimensions=dimensions)
    db.flush()
    duration = (time.perf_counter() - started) * 1000
    logger.info(
        "knowledge_index_built",
        extra={
            "corpus_version": version,
            "embedding_model": model,
            "written": written,
            "unchanged": unchanged,
            "pruned": pruned,
        },
    )
    return IndexBuild(
        corpus_version=version,
        embedding_model=model,
        embedding_backend=backend,
        dimensions=dimensions,
        written=written,
        unchanged=unchanged,
        pruned=pruned,
        duration_ms=duration,
    )


def _register_dataset_version(db: Session, corpus: Corpus, *, model: str, backend: str, dimensions: int) -> None:
    """Record the corpus as a dataset version, the way a trained model is recorded.

    The corpus is as much an input to an answer as a training set is to a prediction, and it gets
    the same treatment: a name, a version, a checksum and the provenance of every file behind it.
    """
    existing = db.execute(
        select(DatasetVersion).where(DatasetVersion.name == DATASET_NAME, DatasetVersion.version == corpus.version)
    ).scalar_one_or_none()
    metadata: dict[str, object] = {
        "counts": corpus.counts,
        "components": dict(corpus.components),
        "characters": sum(len(passage.text) for passage in corpus.passages),
        "embedding_model": model,
        "embedding_backend": backend,
        "dimensions": dimensions,
    }
    if existing is None:
        db.add(
            DatasetVersion(
                name=DATASET_NAME,
                version=corpus.version,
                source="Assembled from this repository's reference data by app/knowledge/corpus.py",
                checksum=corpus.checksum,
                record_count=len(corpus.passages),
                metadata_json=metadata,
                is_active=True,
            )
        )
    else:
        existing.metadata_json = metadata
        existing.is_active = True
    # Only one corpus build is the current one, so that a reader of the table can tell which
    # passages an answer given today would have come from.
    for other in db.execute(
        select(DatasetVersion).where(DatasetVersion.name == DATASET_NAME, DatasetVersion.version != corpus.version)
    ).scalars():
        other.is_active = False


# --- The in-memory index -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class KnowledgeIndex:
    """Every stored chunk of one corpus version under one embedding model, ready to search.

    Built once and reused: the corpus is small, it changes only when the repository does, and
    BM25 needs document frequencies over the whole collection anyway, so there is nothing to be
    gained by fetching rows per query.
    """

    corpus_version: str
    embedding_model: str
    embedding_backend: str
    dimensions: int
    passages: tuple[Passage, ...]
    vectors: tuple[tuple[float, ...], ...]
    #: Unit-length copies, so a cosine is a dot product and no query pays for the square roots.
    _unit: tuple[tuple[float, ...], ...] = field(repr=False, default=())
    #: Term counts with title words weighted up — the document side of BM25F.
    _frequencies: tuple[Counter[str], ...] = field(repr=False, default=())
    _lengths: tuple[int, ...] = field(repr=False, default=())
    _document_frequency: dict[str, int] = field(repr=False, default_factory=dict)
    _average_length: float = field(repr=False, default=0.0)

    @classmethod
    def of(
        cls,
        *,
        corpus_version: str,
        embedding_model: str,
        embedding_backend: str,
        dimensions: int,
        passages: Sequence[Passage],
        vectors: Sequence[Sequence[float]],
    ) -> "KnowledgeIndex":
        frequencies = tuple(_weighted_terms(passage) for passage in passages)
        lengths = tuple(sum(counts.values()) for counts in frequencies)
        document_frequency: dict[str, int] = {}
        for counts in frequencies:
            for word in counts:
                document_frequency[word] = document_frequency.get(word, 0) + 1
        return cls(
            corpus_version=corpus_version,
            embedding_model=embedding_model,
            embedding_backend=embedding_backend,
            dimensions=dimensions,
            passages=tuple(passages),
            vectors=tuple(tuple(float(number) for number in vector) for vector in vectors),
            _unit=tuple(_normalised(vector) for vector in vectors),
            _frequencies=frequencies,
            _lengths=lengths,
            _document_frequency=document_frequency,
            _average_length=(sum(lengths) / len(lengths)) if lengths else 0.0,
        )

    def __len__(self) -> int:
        return len(self.passages)

    @property
    def is_stubbed(self) -> bool:
        """True when no embedding model produced these vectors."""
        return self.embedding_backend == "stub"

    def search(
        self,
        query: str,
        *,
        limit: int = 6,
        kinds: Sequence[str] | None = None,
        candidates: int = CANDIDATES_PER_SIGNAL,
        query_vector: Sequence[float] | None = None,
        minimum_cosine: float = MIN_COSINE,
    ) -> tuple[Retrieved, ...]:
        """Rank passages for a query by fusing cosine similarity and BM25.

        `query_vector` is the query's embedding; without one only the lexical signal runs, which
        is what happens when the embedding model is unreachable mid-session. A search with one
        signal is worse, not broken, and saying so is better than failing.
        """
        allowed = self._allowed(kinds)
        if not allowed:
            return ()
        cosines = self._cosines(query_vector, allowed) if query_vector is not None else {}
        lexical = self._bm25(query, allowed)

        # The offline index contributes no vector candidates of its own. Its vectors are hashed
        # word counts, so the cosine carries no information BM25 does not already have, except the
        # hash collisions: asked for the capital of France it ranked a thyroid passage at 0.18 and
        # would have called that a grounded answer. The cosine is still reported, because seeing
        # that it means nothing here is the point. With a real model the floor applies instead.
        vector_ranks = {} if self.is_stubbed else _ranks(cosines, candidates, minimum=minimum_cosine)
        lexical_ranks = _ranks(lexical, candidates, minimum=1e-9)
        query_terms = set(terms(query))

        fused: list[Retrieved] = []
        for position in vector_ranks.keys() | lexical_ranks.keys():
            vector_rank = vector_ranks.get(position)
            lexical_rank = lexical_ranks.get(position)
            score = sum(1.0 / (RRF_K + rank) for rank in (vector_rank, lexical_rank) if rank is not None)
            fused.append(
                Retrieved(
                    passage=self.passages[position],
                    score=score,
                    cosine=cosines.get(position, 0.0),
                    bm25=lexical.get(position, 0.0),
                    vector_rank=vector_rank,
                    lexical_rank=lexical_rank,
                    matched_terms=tuple(sorted(query_terms & set(self._frequencies[position]))),
                )
            )
        # Ties broken by reference so the same query always returns the same order: an experiment
        # whose results depend on dictionary ordering is not an experiment.
        fused.sort(key=lambda item: (-item.score, -item.cosine, item.passage.reference))
        return tuple(fused[:limit])

    def _allowed(self, kinds: Sequence[str] | None) -> tuple[int, ...]:
        if not kinds:
            return tuple(range(len(self.passages)))
        wanted = set(kinds)
        return tuple(index for index, passage in enumerate(self.passages) if passage.kind in wanted)

    def _cosines(self, query_vector: Sequence[float], allowed: Iterable[int]) -> dict[int, float]:
        if len(query_vector) != self.dimensions:
            raise ValueError(
                f"the query was embedded in {len(query_vector)} dimensions but the index holds "
                f"{self.dimensions}; rebuild the index with the model now configured"
            )
        unit = _normalised(query_vector)
        if not any(unit):
            return {}
        return {index: sum(a * b for a, b in zip(self._unit[index], unit, strict=True)) for index in allowed}

    def _bm25(self, query: str, allowed: Iterable[int], *, k1: float = 1.2, b: float = 0.75) -> dict[int, float]:
        """Okapi BM25 over the index, with the usual parameters and no tuning.

        Two departures from the textbook formula, both earned by what the corpus is:

        - Title words count for `TITLE_WEIGHT` (the document side of BM25F), because a title here
          is the name of the entry and a query term in it usually names what the query is about.
        - A passage matching more of the query's distinct words is preferred over one matching
          fewer of them more often — the old coordination factor. Asked for a "potassium reference
          range" plain BM25 put the glucose panel first, on the strength of "reference" and
          "range" alone, above the panel that actually reports potassium.
        """
        query_terms = set(terms(query))
        if not query_terms or not self._average_length:
            return {}
        total = len(self.passages)
        idf = {
            word: log(1 + (total - frequency + 0.5) / (frequency + 0.5))
            for word in query_terms
            if (frequency := self._document_frequency.get(word, 0)) > 0
        }
        if not idf:
            return {}
        scores: dict[int, float] = {}
        for index in allowed:
            counts = self._frequencies[index]
            length = self._lengths[index] or 1
            score = 0.0
            matched = 0
            for word, weight in idf.items():
                if (frequency := counts.get(word, 0)) == 0:
                    continue
                matched += 1
                score += (
                    weight * (frequency * (k1 + 1)) / (frequency + k1 * (1 - b + b * length / self._average_length))
                )
            if score > 0:
                # Out of the query words the corpus knows at all: one it has never seen can
                # tell two passages apart no better than a coin.
                scores[index] = score * (0.5 + 0.5 * matched / len(idf))
        return scores


def _weighted_terms(passage: Passage) -> Counter[str]:
    """Term counts for one passage, with its title counted `TITLE_WEIGHT` times."""
    counts: Counter[str] = Counter()
    for word in terms(passage.title):
        counts[word] += TITLE_WEIGHT
    for word in terms(passage.body):
        counts[word] += 1
    return counts


def _normalised(vector: Sequence[float]) -> tuple[float, ...]:
    norm = sqrt(sum(float(number) * float(number) for number in vector))
    if norm == 0.0:
        return tuple(0.0 for _ in vector)
    return tuple(float(number) / norm for number in vector)


def _ranks(scores: dict[int, float], candidates: int, *, minimum: float) -> dict[int, int]:
    """The top `candidates` positions above `minimum`, as 1-based ranks."""
    ordered = sorted(
        ((index, score) for index, score in scores.items() if score >= minimum),
        key=lambda pair: (-pair[1], pair[0]),
    )
    return {index: rank for rank, (index, _) in enumerate(ordered[:candidates], start=1)}


# --- Loading and searching -------------------------------------------------------------------

#: One index per (corpus version, embedding model) per process, invalidated by row count. A
#: rebuild writes rows, the count changes, and the next search reloads. Cheaper than reloading a
#: few hundred rows per query, and honest about when it is wrong.
_cache: dict[tuple[str, str], tuple[int, KnowledgeIndex]] = {}


def clear_cache() -> None:
    """Forget every cached index. For tests, and for a process that has just rebuilt one."""
    _cache.clear()


def load_index(db: Session, *, embedding_model: str, corpus_version: str | None = None) -> KnowledgeIndex | None:
    """The stored index for a model, or None when nothing has been built for it.

    With no `corpus_version`, the most recently built version for that model is used — so a
    running API picks up a rebuild without being restarted, and never mixes two versions.
    """
    version = corpus_version or _latest_version(db, embedding_model)
    if version is None:
        return None
    count = (
        db.execute(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.corpus_version == version, KnowledgeChunk.embedding_model == embedding_model)
        ).scalar_one()
        or 0
    )
    if count == 0:
        return None
    key = (version, embedding_model)
    cached = _cache.get(key)
    if cached is not None and cached[0] == count:
        return cached[1]
    chunks = (
        db.execute(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.corpus_version == version, KnowledgeChunk.embedding_model == embedding_model)
            .order_by(KnowledgeChunk.reference)
        )
        .scalars()
        .all()
    )
    index = KnowledgeIndex.of(
        corpus_version=version,
        embedding_model=embedding_model,
        embedding_backend=chunks[0].embedding_backend,
        dimensions=chunks[0].dimensions,
        passages=[_passage_of(chunk) for chunk in chunks],
        vectors=[chunk.embedding for chunk in chunks],
    )
    _cache[key] = (count, index)
    return index


def _latest_version(db: Session, embedding_model: str) -> str | None:
    return db.execute(
        select(KnowledgeChunk.corpus_version)
        .where(KnowledgeChunk.embedding_model == embedding_model)
        .group_by(KnowledgeChunk.corpus_version)
        .order_by(func.max(KnowledgeChunk.created_at).desc())
        .limit(1)
    ).scalar_one_or_none()


def _passage_of(chunk: KnowledgeChunk) -> Passage:
    return Passage(
        kind=chunk.kind,
        source_id=chunk.source_id,
        title=chunk.title,
        body=chunk.body,
        path=chunk.path,
        source_version=chunk.source_version,
        origin=chunk.origin,
        tags=tuple(chunk.tags_json),
    )


def search_knowledge(
    db: Session,
    gateway: Gateway,
    query: str,
    *,
    limit: int = 6,
    kinds: Sequence[str] | None = None,
    minimum_cosine: float = MIN_COSINE,
) -> SearchResult:
    """Search the stored index for a query, embedding the query through the gateway.

    Raises `LookupError` when no index has been built for the configured embedding model: an empty
    result would look like "the corpus has nothing on this", which is a different and much more
    dangerous answer than "nothing has been indexed".
    """
    started = time.perf_counter()
    model = embedding_identity(gateway)
    index = load_index(db, embedding_model=model)
    if index is None:
        raise LookupError(f"no knowledge index has been built for {model}; run `make knowledge`")

    query_vector: tuple[float, ...] | None = None
    try:
        query_vector = gateway.embed([query]).vectors[0]
    except Exception:
        # Lexical-only is a worse search, not a failed one. The caller is told which model the
        # index was built with either way, and the missing vector ranks show in each result.
        logger.warning("knowledge_query_not_embedded", extra={"embedding_model": model}, exc_info=True)

    results = index.search(query, limit=limit, kinds=kinds, query_vector=query_vector, minimum_cosine=minimum_cosine)
    return SearchResult(
        query=query,
        results=results,
        corpus_version=index.corpus_version,
        embedding_model=index.embedding_model,
        embedding_backend=index.embedding_backend,
        searched=len(index),
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def index_status(db: Session, *, embedding_model: str, corpus: Corpus | None = None) -> IndexStatus:
    """Whether there is an index for this model, and whether it matches the current corpus."""
    version = _latest_version(db, embedding_model)
    if version is None:
        return IndexStatus(
            built=False,
            corpus_version="",
            chunks=0,
            embedding_model=embedding_model,
            embedding_backend="",
            dimensions=0,
        )
    row = db.execute(
        select(func.count(), KnowledgeChunk.embedding_backend, KnowledgeChunk.dimensions)
        .where(KnowledgeChunk.corpus_version == version, KnowledgeChunk.embedding_model == embedding_model)
        .group_by(KnowledgeChunk.embedding_backend, KnowledgeChunk.dimensions)
    ).first()
    count, backend, dimensions = row if row is not None else (0, "", 0)
    current = (corpus or build_corpus()).version
    return IndexStatus(
        built=count > 0,
        corpus_version=version,
        chunks=int(count),
        embedding_model=embedding_model,
        embedding_backend=str(backend),
        dimensions=int(dimensions),
        stale=version != current,
    )

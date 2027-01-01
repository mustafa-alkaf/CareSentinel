"""The knowledge index: what gets embedded, and what a search finds.

Two kinds of test here. The ones over the real corpus check that questions a clinician would
actually type return the right entry — those are the ones that caught BM25 ranking two drug
classes above the drug's own monograph. The ones over a three-passage hand-built index check the
ranking rules themselves, where the expected answer can be reasoned about rather than observed.
"""

import uuid
from dataclasses import dataclass, replace

import pytest
from sqlalchemy import select

from app.knowledge.corpus import Corpus, Passage, build_corpus
from app.knowledge.index import (
    DATASET_NAME,
    KnowledgeIndex,
    build_index,
    clear_cache,
    embedding_identity,
    index_status,
    load_index,
    search_knowledge,
)
from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy
from app.llm.stub import StubBackend, hashed_vector
from app.llm.types import Embedding, Generation, LlmUnavailable, Vectors
from app.models.governance import DatasetVersion
from app.models.knowledge import KnowledgeChunk


@pytest.fixture(autouse=True)
def forget_cached_indexes():
    """Each test builds its own index; a cached one from the last test would mask a bug."""
    clear_cache()
    yield
    clear_cache()


@pytest.fixture
def gateway():
    return Gateway(
        backend=StubBackend(),
        models=ModelPolicy(default="test-model", embedding="test-embed", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture(scope="module")
def corpus():
    return build_corpus()


@pytest.fixture
def model_gateway():
    """A gateway whose backend claims to be a model, so its index is stored under the model name."""
    return Gateway(
        backend=_ModelBackend(),
        models=ModelPolicy(default="fake-model", embedding="fake-embed", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture
def indexed_by_model(db_session, model_gateway, corpus):
    build_index(db_session, model_gateway, corpus=corpus)
    db_session.flush()
    return corpus


@pytest.fixture
def indexed(db_session, gateway, corpus):
    """The real corpus, embedded by the offline backend."""
    build_index(db_session, gateway, corpus=corpus)
    db_session.flush()
    return corpus


# --- Building ------------------------------------------------------------------------------


def test_every_passage_is_embedded_once(db_session, gateway, corpus):
    build = build_index(db_session, gateway, corpus=corpus)

    assert build.written == len(corpus.passages)
    assert build.unchanged == 0
    assert build.corpus_version == corpus.version
    stored = db_session.execute(select(KnowledgeChunk)).scalars().all()
    assert len(stored) == len(corpus.passages)
    assert {chunk.reference for chunk in stored} == {passage.reference for passage in corpus.passages}


def test_a_chunk_carries_the_whole_citation(db_session, gateway, corpus):
    build_index(db_session, gateway, corpus=corpus)

    chunk = db_session.execute(
        select(KnowledgeChunk).where(KnowledgeChunk.reference == "drug:ciprofloxacin")
    ).scalar_one()
    assert chunk.path == "data/formulary/formulary.json"
    assert chunk.source_version and chunk.corpus_version == corpus.version
    assert chunk.content_sha256 == corpus.get("drug:ciprofloxacin").sha256
    # The text is stored, not looked up: an answer from an older corpus must still be explainable.
    assert chunk.title == "Ciprofloxacin"
    assert chunk.body


def test_building_twice_embeds_nothing_the_second_time(db_session, gateway, corpus):
    build_index(db_session, gateway, corpus=corpus)
    again = build_index(db_session, gateway, corpus=corpus)

    assert again.written == 0
    assert again.unchanged == len(corpus.passages)
    assert db_session.execute(select(KnowledgeChunk)).scalars().all().__len__() == len(corpus.passages)


def test_an_edited_passage_is_re_embedded_and_not_duplicated(db_session, gateway):
    original = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet."))
    build_index(db_session, gateway, corpus=original)
    edited = Corpus(
        passages=(replace(original.passages[0], body="An antiplatelet. Avoid in children."),),
        components=original.components,
    )

    build = build_index(db_session, gateway, corpus=edited, prune=False)

    assert build.written == 1
    rows = (
        db_session.execute(select(KnowledgeChunk).where(KnowledgeChunk.corpus_version == edited.version))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert "children" in rows[0].body


def test_old_corpus_versions_are_pruned_by_default(db_session, gateway):
    first = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet."))
    build_index(db_session, gateway, corpus=first)
    second = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet. Avoid in children."))

    build = build_index(db_session, gateway, corpus=second)

    assert build.pruned == 1
    versions = set(db_session.execute(select(KnowledgeChunk.corpus_version)).scalars())
    assert versions == {second.version}


def test_keeping_old_versions_leaves_both_indexes_in_place(db_session, gateway):
    first = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet."))
    second = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet. Avoid in children."))
    build_index(db_session, gateway, corpus=first)

    build_index(db_session, gateway, corpus=second, prune=False)

    versions = set(db_session.execute(select(KnowledgeChunk.corpus_version)).scalars())
    assert versions == {first.version, second.version}


def test_the_corpus_is_registered_as_a_dataset_version(db_session, gateway, corpus):
    build_index(db_session, gateway, corpus=corpus)

    record = db_session.execute(
        select(DatasetVersion).where(DatasetVersion.name == DATASET_NAME, DatasetVersion.version == corpus.version)
    ).scalar_one()
    assert record.checksum == corpus.checksum
    assert record.record_count == len(corpus.passages)
    assert record.is_active
    assert record.metadata_json["counts"] == corpus.counts


def test_only_the_current_corpus_build_stays_active(db_session, gateway):
    first = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet."))
    second = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet. Avoid in children."))
    build_index(db_session, gateway, corpus=first)

    build_index(db_session, gateway, corpus=second)

    active = {
        record.version: record.is_active
        for record in db_session.execute(select(DatasetVersion).where(DatasetVersion.name == DATASET_NAME)).scalars()
    }
    assert active == {first.version: False, second.version: True}


def test_a_model_that_changes_mid_build_stops_the_build(db_session, corpus):
    """Half an index under two models would rank nonsense, so the build refuses to produce one."""
    gateway = Gateway(
        backend=_ShiftingBackend(),
        models=ModelPolicy(default="m", embedding="test-embed", per_task={}),
        recorder=LoggingRecorder(),
    )

    with pytest.raises(RuntimeError, match="changed during the build"):
        build_index(db_session, gateway, corpus=corpus, batch_size=8)


def test_the_offline_index_is_stored_under_its_own_name(gateway):
    """Not under the configured model's name: it is not that model's index and never will be."""
    assert embedding_identity(gateway) == "stub"


# --- Searching the real corpus -------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("ciprofloxacin", "drug:ciprofloxacin"),
        ("potassium reference range", "lab_panel:u-and-e"),
        ("how is NEWS2 scored", "scoring:news2"),
        ("crushing chest pain spreading to the arm", "red_flag_rule:rf-acute-coronary-syndrome"),
    ],
)
def test_a_question_finds_the_entry_that_answers_it(db_session, gateway, indexed, query, expected):
    found = search_knowledge(db_session, gateway, query, limit=3)

    assert found.grounded
    assert found.results[0].reference == expected, [item.reference for item in found.results]


def test_a_class_level_interaction_is_found_by_the_drugs_it_covers(db_session, gateway, indexed):
    """The rule is written between classes; a clinician asks by name. Both have to work."""
    found = search_knowledge(db_session, gateway, "warfarin and ibuprofen", limit=6)

    assert "interaction:anticoagulant-nsaid" in found.references


def test_a_question_the_corpus_cannot_answer_returns_nothing(db_session, gateway, indexed):
    """The answer the assistant most needs to be able to give, and the one retrieval must allow."""
    found = search_knowledge(db_session, gateway, "the capital of France", limit=5)

    assert found.results == ()
    assert not found.grounded


def test_a_search_can_be_restricted_to_one_kind_of_passage(db_session, gateway, indexed):
    """Unfiltered, "warfarin" is mostly interaction rules; a prescriber may want the monograph."""
    everything = search_knowledge(db_session, gateway, "warfarin", limit=10)
    assert {item.passage.kind for item in everything.results} != {"drug"}

    found = search_knowledge(db_session, gateway, "warfarin", limit=10, kinds=["drug"])

    assert found.results
    assert {item.passage.kind for item in found.results} == {"drug"}
    assert "drug:warfarin" in found.references


def test_a_search_says_which_model_found_the_passages(db_session, gateway, indexed):
    found = search_knowledge(db_session, gateway, "ciprofloxacin", limit=2)

    assert found.embedding_model == "stub"
    assert found.embedding_backend == "stub"
    assert found.corpus_version == indexed.version
    assert found.searched == len(indexed.passages)


def test_the_offline_index_contributes_no_vector_candidates(db_session, gateway, indexed):
    """Its vectors are hashed word counts: the cosine adds nothing to BM25 except collisions."""
    found = search_knowledge(db_session, gateway, "ciprofloxacin", limit=5)

    assert all(item.vector_rank is None for item in found.results)
    assert all(item.lexical_rank is not None for item in found.results)


def test_the_same_query_always_returns_the_same_order(db_session, gateway, indexed):
    once = search_knowledge(db_session, gateway, "severe headache", limit=8).references
    twice = search_knowledge(db_session, gateway, "severe headache", limit=8).references

    assert once == twice


def test_searching_without_an_index_is_an_error_not_an_empty_answer(db_session, gateway):
    """An empty result would say the corpus has nothing on the subject. It says no such thing."""
    with pytest.raises(LookupError, match="no knowledge index"):
        search_knowledge(db_session, gateway, "ciprofloxacin")


def test_a_search_falls_back_to_words_when_the_query_cannot_be_embedded(db_session, model_gateway, indexed_by_model):
    """A model that stops answering mid-session leaves a worse search, not a broken one."""
    broken = replace(model_gateway, backend=_FailingEmbedBackend())

    found = search_knowledge(db_session, broken, "ciprofloxacin", limit=3)

    assert found.results[0].reference == "drug:ciprofloxacin"
    assert all(item.cosine == 0.0 for item in found.results)
    assert all(item.vector_rank is None for item in found.results)


def test_a_model_backed_index_ranks_by_both_signals(db_session, model_gateway, indexed_by_model):
    """The floor is set for a real embedding model; these stand-in vectors need it lowered."""
    found = search_knowledge(db_session, model_gateway, "ciprofloxacin", limit=5, minimum_cosine=0.1)

    assert found.embedding_model == "fake-embed"
    assert found.embedding_backend == "fake"
    assert any(item.vector_rank is not None for item in found.results)
    assert any(item.lexical_rank is not None for item in found.results)
    # Not first place: these stand-in vectors are hashed word counts, and the drug-class passage
    # they rank above the monograph is the artefact that keeps the offline index out of the vector
    # half of the search in the first place. What this test fixes is that both halves ran.
    assert "drug:ciprofloxacin" in found.references


# --- The ranking rules, on a hand-built index ------------------------------------------------


def _small_index(*, backend: str = "model") -> KnowledgeIndex:
    """Three passages and three vectors, chosen so each ranking rule can be checked alone."""
    passages = (
        _passage("drug", "alpha", "Alphacillin", "An antibiotic for chest infection. Take with food."),
        _passage("drug", "beta", "Betamol", "For fever. Alphacillin is not a substitute for Betamol."),
        _passage("note", "gamma", "Breathlessness", "Sudden shortness of breath needs urgent assessment."),
    )
    # Four dimensions for three passages, so the fourth axis is "unlike every passage here" --
    # with three orthogonal vectors in three dimensions, no query can be far from all of them.
    vectors = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
    return KnowledgeIndex.of(
        corpus_version="test",
        embedding_model="test-embed",
        embedding_backend=backend,
        dimensions=4,
        passages=passages,
        vectors=vectors,
    )


def test_a_name_in_the_title_outranks_the_same_name_in_a_body():
    """Betamol's entry mentions Alphacillin twice; Alphacillin's entry is about it."""
    index = _small_index()

    results = index.search("alphacillin", limit=2)

    assert results[0].reference == "drug:alpha"


def test_a_passage_matching_more_of_the_query_is_preferred():
    index = _small_index()

    results = index.search("alphacillin chest infection", limit=2)

    assert results[0].reference == "drug:alpha"
    assert results[0].matched_terms == ("alphacillin", "chest", "infection")


def test_the_vector_signal_can_find_a_passage_that_shares_no_words():
    """What an embedding model is for, and the reason the offline index is marked as lesser."""
    index = _small_index()

    results = index.search("i am struggling to get enough air", limit=1, query_vector=(0.0, 0.0, 1.0, 0.0))

    assert results[0].reference == "note:gamma"
    assert results[0].vector_rank == 1
    assert results[0].lexical_rank is None


def test_a_vector_below_the_floor_is_not_a_candidate():
    index = _small_index()

    distant = index.search("unrelated wording entirely", limit=3, query_vector=(0.0, 0.0, 0.0, 1.0))

    assert distant == ()


def test_the_floor_can_be_lowered_for_a_model_that_needs_it():
    index = _small_index()

    results = index.search("unrelated wording entirely", limit=3, query_vector=(0.5, 0.5, 0.5, 0.5), minimum_cosine=0.4)

    assert len(results) == 3


def test_a_query_embedded_in_the_wrong_number_of_dimensions_says_so():
    index = _small_index()

    with pytest.raises(ValueError, match="rebuild the index"):
        index.search("alphacillin", query_vector=(1.0, 0.0, 0.0))


def test_both_signals_finding_a_passage_rank_it_above_either_alone():
    index = _small_index()

    results = index.search("alphacillin", limit=3, query_vector=(0.0, 0.0, 1.0, 0.0))

    # Alphacillin wins lexically, gamma wins on the vector; the one with two votes is not here,
    # so the two single-vote passages are ordered by their rank in their own list.
    assert {item.reference for item in results} == {"drug:alpha", "drug:beta", "note:gamma"}
    both = index.search("alphacillin", limit=3, query_vector=(1.0, 0.0, 0.0, 0.0))
    assert both[0].reference == "drug:alpha"
    assert both[0].score > results[0].score


def test_an_empty_kind_filter_matches_nothing_rather_than_everything():
    index = _small_index()

    assert index.search("alphacillin", kinds=["nonexistent"]) == ()


# --- Loading and caching ----------------------------------------------------------------------


def test_an_index_is_loaded_once_and_reused(db_session, gateway, indexed):
    first = load_index(db_session, embedding_model="stub")
    second = load_index(db_session, embedding_model="stub")

    assert first is second


def test_a_rebuild_is_picked_up_without_a_restart(db_session, gateway):
    small = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet."))
    build_index(db_session, gateway, corpus=small)
    db_session.flush()
    before = load_index(db_session, embedding_model="stub")
    assert before is not None and len(before) == 1

    bigger = Corpus(
        passages=(
            *small.passages,
            _passage("drug", "ibuprofen", "Ibuprofen", "An anti-inflammatory."),
        ),
        components=small.components,
    )
    build_index(db_session, gateway, corpus=bigger)
    db_session.flush()

    after = load_index(db_session, embedding_model="stub")
    assert after is not None and len(after) == 2


def test_nothing_is_loaded_for_a_model_that_has_no_index(db_session, gateway, indexed):
    assert load_index(db_session, embedding_model="nomic-embed-text") is None


# --- Status -----------------------------------------------------------------------------------


def test_status_reports_no_index_before_one_is_built(db_session):
    status = index_status(db_session, embedding_model="stub", corpus=_corpus_of(_passage("drug", "a", "A", "b")))

    assert not status.built
    assert status.chunks == 0


def test_status_reports_a_current_index(db_session, gateway, indexed):
    status = index_status(db_session, embedding_model="stub", corpus=indexed)

    assert status.built and not status.stale
    assert status.chunks == len(indexed.passages)
    assert status.embedding_backend == "stub"
    assert status.dimensions == 256


def test_status_reports_an_index_built_from_older_reference_data(db_session, gateway):
    old = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet."))
    build_index(db_session, gateway, corpus=old)
    db_session.flush()
    new = _corpus_of(_passage("drug", "aspirin", "Aspirin", "An antiplatelet. Avoid in children."))

    status = index_status(db_session, embedding_model="stub", corpus=new)

    assert status.built and status.stale


# --- The endpoint ------------------------------------------------------------------------------


def test_a_clinician_can_search_the_corpus(client, make_token, db_session, gateway, indexed):
    response = client.get(
        "/api/v1/assistant/knowledge/search",
        params={"q": "ciprofloxacin", "limit": 3},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    assert body["results"][0]["passage"]["reference"] == "drug:ciprofloxacin"
    assert "data/formulary/formulary.json" in body["results"][0]["passage"]["citation"]
    assert body["results"][0]["matched_terms"] == ["ciprofloxacin"]


def test_the_search_warns_that_the_offline_index_matched_on_words(client, make_token, indexed):
    response = client.get(
        "/api/v1/assistant/knowledge/search",
        params={"q": "ciprofloxacin"},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    assert "word overlap" in response.json()["notice"]


def test_searching_with_nothing_indexed_is_reported_as_unavailable(client, make_token):
    response = client.get(
        "/api/v1/assistant/knowledge/search",
        params={"q": "ciprofloxacin"},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    assert response.status_code == 503
    assert "make knowledge" in response.json()["detail"]


def test_patients_cannot_search_the_clinical_reference_corpus(client, make_token, indexed):
    response = client.get(
        "/api/v1/assistant/knowledge/search",
        params={"q": "ciprofloxacin"},
        headers={"Authorization": f"Bearer {make_token(['patient'])}"},
    )

    assert response.status_code == 403


def test_the_assistant_status_says_whether_the_corpus_is_indexed(client, make_token, indexed):
    response = client.get("/api/v1/assistant/status", headers={"Authorization": f"Bearer {make_token(['doctor'])}"})

    knowledge = response.json()["knowledge"]
    assert knowledge["built"] is True
    assert knowledge["stale"] is False
    assert knowledge["chunks"] == len(indexed.passages)
    assert knowledge["embedding_backend"] == "stub"


def test_the_assistant_status_admits_when_nothing_is_indexed(client, make_token):
    response = client.get("/api/v1/assistant/status", headers={"Authorization": f"Bearer {make_token(['doctor'])}"})

    assert response.json()["knowledge"]["built"] is False


# --- Storage ------------------------------------------------------------------------------------


def test_a_vector_survives_the_round_trip(db_session):
    """On SQLite the column is a JSON array; the caller must not be able to tell."""
    values = (0.1, -0.25, 3.5, 0.0)
    db_session.add(_chunk(embedding=values))
    db_session.flush()
    db_session.expire_all()

    stored = db_session.execute(select(KnowledgeChunk)).scalar_one()
    assert stored.embedding == values
    assert isinstance(stored.embedding, tuple)


def test_two_embedding_models_can_index_the_same_corpus_side_by_side(db_session):
    db_session.add(_chunk(embedding_model="stub", dimensions=3, embedding=(1.0, 0.0, 0.0)))
    db_session.add(_chunk(embedding_model="nomic-embed-text", dimensions=4, embedding=(1.0, 0.0, 0.0, 0.0)))
    db_session.flush()

    assert len(db_session.execute(select(KnowledgeChunk)).scalars().all()) == 2


# --- Helpers --------------------------------------------------------------------------------------


def _passage(kind: str, source_id: str, title: str, body: str) -> Passage:
    return Passage(kind=kind, source_id=source_id, title=title, body=body, path="test/data.json", source_version="1")


def _corpus_of(*passages: Passage) -> Corpus:
    return Corpus(passages=passages, components={"test": "1"})


def _chunk(**overrides) -> KnowledgeChunk:
    values = {
        "corpus_version": "1+abcdef01",
        "reference": f"drug:{uuid.uuid4().hex[:8]}",
        "kind": "drug",
        "source_id": "aspirin",
        "title": "Aspirin",
        "body": "An antiplatelet.",
        "path": "data/formulary/formulary.json",
        "source_version": "1",
        "origin": "",
        "tags_json": [],
        "content_sha256": "0" * 64,
        "embedding_model": "stub",
        "embedding_backend": "stub",
        "dimensions": 4,
        "embedding": (0.0, 0.0, 0.0, 0.0),
    }
    return KnowledgeChunk(**{**values, **overrides})


@dataclass(frozen=True, slots=True)
class _ShiftingBackend:
    """A backend whose embedding size changes after the first call."""

    calls: list[int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "calls", [])

    @property
    def name(self) -> str:
        return "shifting"

    def health(self):  # pragma: no cover - not exercised
        raise NotImplementedError

    def generate(self, request: Generation):  # pragma: no cover - not exercised
        raise NotImplementedError

    def embed(self, request: Embedding) -> Vectors:
        self.calls.append(len(request.texts))
        dimensions = 4 if len(self.calls) <= 2 else 8
        return Vectors(
            vectors=tuple(tuple(0.1 for _ in range(dimensions)) for _ in request.texts),
            model="shifting",
            backend="shifting" if len(self.calls) <= 2 else "other",
            dimensions=dimensions,
            duration_ms=0.0,
        )


@dataclass(frozen=True, slots=True)
class _ModelBackend:
    """Stands in for an installed embedding model: the same hashed vectors, not labelled `stub`.

    The offline backend is deliberately excluded from the vector half of the search, so testing
    that half at all needs a backend the index treats as a model. What it embeds with does not
    matter here; that it is not the fallback does.
    """

    @property
    def name(self) -> str:
        return "fake"

    def health(self):  # pragma: no cover - not exercised
        raise NotImplementedError

    def generate(self, request: Generation):  # pragma: no cover - not exercised
        raise NotImplementedError

    def embed(self, request: Embedding) -> Vectors:
        return Vectors(
            vectors=tuple(hashed_vector(text) for text in request.texts),
            model="fake-embed",
            backend=self.name,
            dimensions=256,
            duration_ms=0.0,
        )


@dataclass(frozen=True, slots=True)
class _FailingEmbedBackend:
    """Reachable for everything except embedding, which is how a half-down Ollama behaves."""

    @property
    def name(self) -> str:
        return "failing"

    def health(self):  # pragma: no cover - not exercised
        raise NotImplementedError

    def generate(self, request: Generation):  # pragma: no cover - not exercised
        raise NotImplementedError

    def embed(self, request: Embedding) -> Vectors:
        raise LlmUnavailable("the embedding model is not loaded")

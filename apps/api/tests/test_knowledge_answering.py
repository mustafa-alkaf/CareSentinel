"""Answering from the corpus: what gets through the gates, and what does not.

The model is a test double here, returning whatever answer a test needs it to return. That is the
point: the interesting behaviour is not what a model says but what happens to a model that cites a
passage it was never given, states a dose that appears nowhere, or answers a question retrieval
already found nothing for.
"""

import json
from dataclasses import dataclass, field

import pytest

from app.knowledge.answering import (
    SUPPORT_WARNING,
    GroundedAnswer,
    Refusal,
    _prompt,
    answer_from_corpus,
    lexical_support,
    unsupported_numbers,
)
from app.knowledge.corpus import Passage, build_corpus
from app.knowledge.index import build_index, clear_cache, search_knowledge
from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy
from app.llm.stub import StubBackend, hashed_vector, registered_tasks
from app.llm.types import Completion, Embedding, Generation, Health, LlmUnavailable, Task, Vectors


@pytest.fixture(autouse=True)
def forget_cached_indexes():
    clear_cache()
    yield
    clear_cache()


@pytest.fixture(scope="module")
def corpus():
    return build_corpus()


@dataclass(slots=True)
class _Answering:
    """A backend that answers with whatever a test puts in `payload`, and records what it was asked."""

    payload: object = None
    error: Exception | None = None
    calls: list[Generation] = field(default_factory=list)

    @property
    def name(self) -> str:
        return "fake"

    def health(self) -> Health:
        return Health(backend=self.name, reachable=True, models=("fake-model",))

    def generate(self, request: Generation) -> Completion:
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return Completion(
            text=json.dumps(self.payload),
            model="fake-model",
            backend=self.name,
            duration_ms=1.0,
        )

    def embed(self, request: Embedding) -> Vectors:
        return Vectors(
            vectors=tuple(hashed_vector(text) for text in request.texts),
            model="fake-embed",
            backend=self.name,
            dimensions=256,
            duration_ms=0.0,
        )


@pytest.fixture
def backend():
    return _Answering()


@pytest.fixture
def gateway(backend):
    return Gateway(
        backend=backend,
        models=ModelPolicy(default="fake-model", embedding="fake-embed", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture
def indexed(db_session, gateway, corpus):
    build_index(db_session, gateway, corpus=corpus)
    db_session.flush()
    return corpus


def _answer(answered=True, answer="Ciprofloxacin can cause tendon damage.", citations=("drug:ciprofloxacin",)):
    return {"answered": answered, "answer": answer, "citations": list(citations)}


# --- The gates ------------------------------------------------------------------------------


def test_a_question_the_corpus_does_not_cover_never_reaches_a_model(db_session, gateway, backend, indexed):
    """The cheapest guardrail there is: do not ask a model a question with no source to answer from."""
    grounded = answer_from_corpus(db_session, gateway, "What is the capital of France?")

    assert not grounded.answered
    assert grounded.refusal is Refusal.NOT_IN_CORPUS
    assert backend.calls == []
    assert grounded.shown == ()


def test_an_answer_with_a_valid_citation_is_returned(db_session, gateway, backend, indexed):
    backend.payload = _answer()

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert grounded.answered
    assert grounded.refusal is None
    assert [item.reference for item in grounded.citations] == ["drug:ciprofloxacin"]
    assert grounded.answer == "Ciprofloxacin can cause tendon damage."


def test_a_model_that_says_the_passages_do_not_answer_is_believed(db_session, gateway, backend, indexed):
    backend.payload = _answer(answered=False, answer="The passages do not give a paediatric dose.", citations=())

    grounded = answer_from_corpus(db_session, gateway, "What is the paediatric dose of ciprofloxacin?")

    assert not grounded.answered
    assert grounded.refusal is Refusal.NOT_IN_PASSAGES
    assert "paediatric dose" in grounded.answer
    # The passages still come back: the clinician can read what the question did match.
    assert grounded.shown


def test_an_invented_citation_is_dropped(db_session, gateway, backend, indexed):
    backend.payload = _answer(citations=("drug:ciprofloxacin", "drug:not-a-real-medicine"))

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert grounded.answered
    assert [item.reference for item in grounded.citations] == ["drug:ciprofloxacin"]
    # An answer that is shown carries no invented references; the bad one is gone, not hidden.
    assert grounded.invented_citations == ()


def test_an_answer_whose_citations_were_all_invented_is_refused(db_session, gateway, backend, indexed):
    backend.payload = _answer(citations=("drug:invented", "rule:also-invented"))

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert not grounded.answered
    assert grounded.refusal is Refusal.UNSUPPORTED
    assert grounded.invented_citations == ("drug:invented", "rule:also-invented")
    # The model's text is not shown at all: there is nothing to check it against.
    assert "tendon" not in grounded.answer
    assert grounded.shown


def test_an_answer_citing_nothing_is_refused(db_session, gateway, backend, indexed):
    backend.payload = _answer(citations=())

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert not grounded.answered
    assert grounded.refusal is Refusal.UNSUPPORTED


def test_the_same_passage_cited_twice_is_counted_once(db_session, gateway, backend, indexed):
    backend.payload = _answer(citations=("drug:ciprofloxacin", "drug:ciprofloxacin"))

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert [item.reference for item in grounded.citations] == ["drug:ciprofloxacin"]


def test_a_model_that_cannot_be_reached_is_reported_with_the_passages(db_session, gateway, backend, indexed):
    backend.error = LlmUnavailable("ollama is not running")

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert not grounded.answered
    assert grounded.refusal is Refusal.MODEL_FAILED
    assert grounded.shown, "the passages are still worth reading when the model is not there"


# --- The prompt -------------------------------------------------------------------------------


def test_the_prompt_carries_every_passage_under_its_own_reference(db_session, gateway, indexed):
    found = search_knowledge(db_session, gateway, "ciprofloxacin", limit=3)

    prompt = _prompt("What are the cautions?", found.results)

    for item in found.results:
        assert f"PASSAGE {item.reference}" in prompt
        assert item.passage.title in prompt
    assert prompt.count("END PASSAGE") == len(found.results)
    assert prompt.rstrip().endswith("QUESTION: What are the cautions?")


def test_the_model_is_shown_the_passages_and_the_rules(db_session, gateway, backend, indexed):
    backend.payload = _answer()

    answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    request = backend.calls[0]
    assert request.task is Task.KNOWLEDGE_ANSWER
    assert request.messages[0].role == "system"
    assert "only the passages" in request.messages[0].content
    assert "PASSAGE drug:ciprofloxacin" in request.messages[1].content
    # The schema constrains decoding, so a model cannot answer in the wrong shape in the first place.
    assert request.schema == GroundedAnswer.model_json_schema()


# --- Numbers ------------------------------------------------------------------------------------


def _cited(text: str) -> tuple[Passage, ...]:
    """The checks read passages, not search results: the triage explanation cites passages it
    chose rather than passages it searched for, and is checked by exactly the same two functions."""
    return (Passage(kind="drug", source_id="x", title="X", body=text, path="p", source_version="1"),)


@pytest.mark.parametrize(
    ("answer", "passage", "expected"),
    [
        ("Give 500 mg twice daily.", "Available as 500 mg tablet.", ()),
        ("Give 750 mg twice daily.", "Available as 500 mg tablet.", ("750",)),
        ("There are three cautions and 2 of them matter.", "A caution.", ()),
        ("Give 500mg.", "Available as 500 mg tablet.", ()),
        ("The range is 3.50 to 5.30.", "Reference range 3.5 to 5.3 mmol/L.", ()),
        ("The range is 0.5 mmol/L.", "Reference range 5 to 50.", ("0.5",)),
        ("Escalate above 92% and below 41.", "Escalate above 92%.", ("41",)),
    ],
)
def test_a_number_not_in_the_cited_passages_is_flagged(answer, passage, expected):
    """The check a reader cannot do without the passages: a wrong sentence is recoverable, a wrong dose is not."""
    assert unsupported_numbers(answer, _cited(passage)) == expected


def test_an_unsupported_number_is_reported_on_the_answer(db_session, gateway, backend, indexed):
    backend.payload = _answer(answer="Give ciprofloxacin 750 mg twice daily.")

    grounded = answer_from_corpus(db_session, gateway, "What dose of ciprofloxacin?")

    assert grounded.answered, "a flagged number is a warning, not a refusal"
    assert "750" in grounded.unsupported_numbers
    assert grounded.needs_review
    assert any("750" in warning for warning in grounded.warnings)


# --- Support ---------------------------------------------------------------------------------------


def test_support_ignores_words_taken_from_the_question():
    """An answer that repeats the question back is not thereby supported by anything."""
    cited = _cited("Tendon damage is a known effect.")

    assert lexical_support("ciprofloxacin ciprofloxacin ciprofloxacin", "ciprofloxacin", cited) == 0.0


def test_support_is_the_share_of_the_answer_found_in_its_passages():
    cited = _cited("Tendon damage is a known effect.")

    assert lexical_support("tendon damage", "any question", cited) == 1.0
    assert lexical_support("tendon rupture", "any question", cited) == 0.5


def test_a_loosely_supported_answer_is_flagged_for_review(db_session, gateway, backend, indexed):
    backend.payload = _answer(answer="Prefer an alternative where the joint discomfort risk outweighs benefit.")

    grounded = answer_from_corpus(db_session, gateway, "What are the cautions for ciprofloxacin?")

    assert grounded.support < SUPPORT_WARNING
    assert grounded.needs_review
    assert any("not in the passages" in warning for warning in grounded.warnings)


# --- With no model installed ---------------------------------------------------------------------


@pytest.fixture
def offline_gateway():
    return Gateway(
        backend=StubBackend(),
        models=ModelPolicy(default="fake-model", embedding="fake-embed", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture
def offline_indexed(db_session, offline_gateway, corpus):
    build_index(db_session, offline_gateway, corpus=corpus)
    db_session.flush()
    return corpus


def test_the_offline_answer_is_registered_as_the_fallback():
    """Importing the package registers it; without that, the offline answer is a synthesised stub."""
    assert Task.KNOWLEDGE_ANSWER in registered_tasks()


def test_with_no_model_the_top_passage_is_quoted_and_cited(db_session, offline_gateway, offline_indexed):
    """The regression that matters: it once cited the *second* passage, because the flattened
    prompt it read prefixes each message with its role and pushed the first one off its line."""
    found = search_knowledge(db_session, offline_gateway, "warfarin and ibuprofen", limit=5)
    grounded = answer_from_corpus(db_session, offline_gateway, "warfarin and ibuprofen")

    assert grounded.answered
    assert [item.reference for item in grounded.citations] == [found.results[0].reference]
    assert found.results[0].passage.title in grounded.answer


def test_the_offline_answer_says_it_was_not_written_by_a_model(db_session, offline_gateway, offline_indexed):
    grounded = answer_from_corpus(db_session, offline_gateway, "ciprofloxacin")

    assert not grounded.is_real
    assert grounded.from_offline_template
    assert any("No language model is installed" in warning for warning in grounded.warnings)
    assert "not been read against the question" in grounded.answer


def test_the_offline_answer_is_not_flagged_for_loose_support(db_session, offline_gateway, offline_indexed):
    """It is a quotation; what scores as unsupported is the sentence saying it is a quotation."""
    grounded = answer_from_corpus(db_session, offline_gateway, "ciprofloxacin")

    assert not grounded.needs_review
    assert not any("not in the passages" in warning for warning in grounded.warnings)


def test_a_refusal_from_retrieval_is_not_blamed_on_the_missing_model(db_session, offline_gateway, offline_indexed):
    grounded = answer_from_corpus(db_session, offline_gateway, "What is the capital of France?")

    assert grounded.refusal is Refusal.NOT_IN_CORPUS
    assert not grounded.from_offline_template
    assert grounded.warnings == ()


# --- The endpoint -------------------------------------------------------------------------------


def test_a_clinician_can_ask_a_reference_question(client, make_token, db_session, offline_gateway, offline_indexed):
    response = client.post(
        "/api/v1/assistant/knowledge/ask",
        json={"question": "What are the cautions for ciprofloxacin?"},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answered"] is True
    assert body["citations"]
    assert "data/formulary/formulary.json" in body["citations"][0]["passage"]["citation"]
    assert body["shown"]
    assert body["backend"] == "stub"


def test_the_endpoint_returns_the_refusal_and_the_passages(client, make_token, offline_indexed):
    response = client.post(
        "/api/v1/assistant/knowledge/ask",
        json={"question": "What is the capital of France?"},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    body = response.json()
    assert body["answered"] is False
    assert body["refusal"] == "not_in_corpus"
    assert body["citations"] == []


def test_asking_with_nothing_indexed_is_reported_as_unavailable(client, make_token):
    response = client.post(
        "/api/v1/assistant/knowledge/ask",
        json={"question": "What are the cautions for ciprofloxacin?"},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    assert response.status_code == 503


def test_patients_cannot_ask_the_reference_assistant(client, make_token, offline_indexed):
    response = client.post(
        "/api/v1/assistant/knowledge/ask",
        json={"question": "What are the cautions for ciprofloxacin?"},
        headers={"Authorization": f"Bearer {make_token(['patient'])}"},
    )

    assert response.status_code == 403


def test_a_question_must_be_a_question(client, make_token, offline_indexed):
    response = client.post(
        "/api/v1/assistant/knowledge/ask",
        json={"question": "a"},
        headers={"Authorization": f"Bearer {make_token(['doctor'])}"},
    )

    assert response.status_code == 422

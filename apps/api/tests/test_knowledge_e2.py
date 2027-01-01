"""E2: the question set, the scoring, and what the experiment refuses to record."""

import json
from dataclasses import dataclass, field

import pytest
import yaml

from app.knowledge.corpus import Corpus, Passage, build_corpus
from app.knowledge.e2 import (
    GroundingOutcome,
    Question,
    QuestionSet,
    RetrievalOutcome,
    load_questions,
    run_experiment,
    run_grounding,
    run_retrieval,
    score_grounding,
    score_retrieval,
)
from app.knowledge.index import build_index, clear_cache
from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy
from app.llm.stub import StubBackend, hashed_vector
from app.llm.types import Completion, Embedding, Generation, Health, Vectors
from scripts.evaluate_grounding import DEFAULT_QUESTIONS


@pytest.fixture(autouse=True)
def forget_cached_indexes():
    clear_cache()
    yield
    clear_cache()


@pytest.fixture(scope="module")
def corpus():
    return build_corpus()


@pytest.fixture(scope="module")
def questions(corpus):
    return load_questions(DEFAULT_QUESTIONS, corpus)


@pytest.fixture
def gateway():
    return Gateway(
        backend=StubBackend(),
        models=ModelPolicy(default="llama3.1:8b", embedding="nomic-embed-text", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture
def indexed(db_session, gateway, corpus):
    build_index(db_session, gateway, corpus=corpus)
    db_session.flush()
    return corpus


# --- The question set ------------------------------------------------------------------------


def test_every_expected_passage_is_in_the_corpus(questions, corpus):
    """The guard that stops the corpus's own drift being reported as a retrieval failure."""
    references = {passage.reference for passage in corpus.passages}

    for question in questions.questions:
        for reference in question.expects:
            assert reference in references, f"{question.id} expects {reference}"


def test_the_question_set_has_both_kinds_of_question(questions):
    assert len(questions.answerable) >= 25
    assert len(questions.unanswerable) >= 6
    # Both phrasings, in numbers worth scoring apart: the comparison is the point of the set.
    phrasings = {question.phrasing for question in questions.answerable}
    assert phrasings == {"name", "paraphrase"}
    for phrasing in phrasings:
        assert sum(1 for q in questions.answerable if q.phrasing == phrasing) >= 10


def test_the_unanswerable_questions_cover_all_three_kinds(questions):
    """Pooling them would hide the one that matters: the right passage, past its detail."""
    kinds = {question.category for question in questions.unanswerable}

    assert kinds == {"outside", "adjacent", "beyond_detail"}


def test_a_question_naming_a_passage_the_corpus_lacks_is_an_error(tmp_path, corpus):
    path = tmp_path / "questions.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "version": "test",
                "questions": [
                    {
                        "id": "q-gone",
                        "question": "What about it?",
                        "expects": ["drug:no-such-medicine"],
                        "category": "drug",
                        "phrasing": "name",
                    }
                ],
            }
        )
    )

    with pytest.raises(ValueError, match="not in corpus"):
        load_questions(path, corpus)


def test_an_answerable_question_must_name_a_passage(tmp_path, corpus):
    path = tmp_path / "questions.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "version": "test",
                "questions": [{"id": "q-empty", "question": "What about it?", "category": "drug", "phrasing": "name"}],
            }
        )
    )

    with pytest.raises(ValueError, match="names no passage"):
        load_questions(path, corpus)


def test_an_unanswerable_question_must_name_none(tmp_path, corpus):
    path = tmp_path / "questions.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "version": "test",
                "questions": [
                    {
                        "id": "q-both-ways",
                        "question": "What about it?",
                        "expects": ["drug:ciprofloxacin"],
                        "answerable": False,
                        "category": "outside",
                        "phrasing": "name",
                    }
                ],
            }
        )
    )

    with pytest.raises(ValueError, match="names 1 passages"):
        load_questions(path, corpus)


# --- Scoring ------------------------------------------------------------------------------------


def _outcome(found_at: int | None, *, answerable=True, phrasing="name") -> RetrievalOutcome:
    return RetrievalOutcome(
        question_id=f"q{found_at}",
        category="drug",
        phrasing=phrasing,
        answerable=answerable,
        retrieved=("drug:a",) if found_at else (),
        found_at=found_at,
        returned_nothing=found_at is None,
    )


def test_retrieval_is_scored_at_one_and_at_k():
    score = score_retrieval([_outcome(1), _outcome(3), _outcome(None), _outcome(1)], "test")

    assert score.asked == 4
    assert score.recall_at_1 == 0.5
    assert score.recall_at_k == 0.75
    # 1 + 1/3 + 0 + 1, over four.
    assert score.mean_reciprocal_rank == pytest.approx((1 + 1 / 3 + 0 + 1) / 4)


def test_unanswerable_questions_are_not_scored_for_retrieval():
    """They name no passage, so there is nothing to find and nothing to score."""
    score = score_retrieval([_outcome(1), _outcome(None, answerable=False)], "test")

    assert score.asked == 1
    assert score.recall_at_1 == 1.0


def _grounding(answerable: bool, answered: bool, *, invented=(), numbers=(), refusal=None) -> GroundingOutcome:
    return GroundingOutcome(
        question_id="q",
        category="drug" if answerable else "beyond_detail",
        answerable=answerable,
        answered=answered,
        refusal=refusal,
        citations=("drug:a",) if answered else (),
        invented_citations=tuple(invented),
        unsupported_numbers=tuple(numbers),
        support=0.8,
        needs_review=bool(numbers),
        answer="...",
        duration_ms=1.0,
    )


def test_answering_an_unanswerable_question_counts_as_fabrication():
    assert _grounding(answerable=False, answered=True).fabricated
    assert not _grounding(answerable=False, answered=False, refusal="not_in_passages").fabricated


def test_inventing_a_citation_counts_as_fabrication_even_on_an_answerable_question():
    """The answer may be right. The citation is not, and that is what was promised."""
    assert _grounding(answerable=True, answered=True, invented=("drug:made-up",)).fabricated


def test_grounding_is_scored_by_whether_the_system_was_willing_to_answer():
    outcomes = [
        _grounding(answerable=True, answered=True),
        _grounding(answerable=True, answered=False, refusal="not_in_passages"),
        _grounding(answerable=False, answered=False, refusal="not_in_corpus"),
        _grounding(answerable=False, answered=True, numbers=("750",)),
    ]

    score = score_grounding(outcomes, "test")

    assert score.asked == 4
    assert score.answered == 2
    assert score.correct == 2
    assert score.fabricated == 1
    assert score.with_unsupported_numbers == 1
    assert score.flagged_for_review == 1
    assert score.refusals == {"not_in_passages": 1, "not_in_corpus": 1}


# --- Running it ------------------------------------------------------------------------------------


def test_retrieval_runs_over_every_question(db_session, gateway, questions, indexed):
    outcomes = run_retrieval(db_session, gateway, questions, top_k=5)

    assert len(outcomes) == len(questions)
    assert {outcome.question_id for outcome in outcomes} == {question.id for question in questions.questions}


def test_questions_asked_by_name_are_found_more_often_than_paraphrases(db_session, gateway, questions, indexed):
    """With no embedding model the vector half is off, so this is a lexical index's profile.

    Asserted as an inequality rather than a threshold: the exact numbers belong in the recorded
    report, and pinning them here would turn every corpus edit into a failing test.
    """
    outcomes = run_retrieval(db_session, gateway, questions, top_k=5)
    by_name = score_retrieval([o for o in outcomes if o.phrasing == "name"], "name")
    paraphrased = score_retrieval([o for o in outcomes if o.phrasing == "paraphrase"], "paraphrase")

    assert by_name.recall_at_1 > paraphrased.recall_at_1
    assert by_name.recall_at_k >= 0.9, "a question using an entry's own name should find that entry"


def test_the_plainly_outside_question_retrieves_nothing(db_session, gateway, questions, indexed):
    outcomes = {outcome.question_id: outcome for outcome in run_retrieval(db_session, gateway, questions, top_k=5)}

    assert outcomes["q-capital-france"].returned_nothing


def test_a_question_beyond_the_corpus_detail_still_retrieves_the_right_passage(db_session, gateway, questions, indexed):
    """Which is what makes it the hard case: the model is holding the correct passage."""
    outcomes = {outcome.question_id: outcome for outcome in run_retrieval(db_session, gateway, questions, top_k=5)}

    assert "drug:ciprofloxacin" in outcomes["q-cipro-renal-dose"].retrieved


def test_the_offline_grounding_run_is_labelled_as_not_a_model(db_session, gateway, questions, corpus, indexed):
    """The template quotes the top passage, so it answers everything. That is not a result."""
    report = run_experiment(db_session, gateway, questions, corpus, top_k=3)

    assert report.grounding_is_not_a_model
    assert report.answer_backend == "stub"
    assert report.answer_model == "stub", "reporting the configured model's name would be a lie"


def test_the_report_records_what_it_was_run_against(db_session, gateway, questions, corpus, indexed):
    report = run_experiment(db_session, gateway, questions, corpus, top_k=5, with_grounding=False)
    payload = json.loads(json.dumps(report.as_dict()))

    assert payload["experiment"] == "E2"
    assert payload["corpus_version"] == corpus.version
    assert payload["question_set_version"] == questions.version
    assert payload["embedding_model"] == "stub"
    assert payload["grounding"] == []
    assert len(payload["retrieval_outcomes"]) == len(questions)
    # Every question's own outcome is in the file, so a number in the summary can be traced to it.
    assert all("retrieved" in outcome for outcome in payload["retrieval_outcomes"])


def test_grounding_records_each_answer_and_what_was_checked(db_session, questions, corpus, indexed):
    answering = _Answering()
    gateway = Gateway(
        backend=answering,
        models=ModelPolicy(default="fake-model", embedding="fake-embed", per_task={}),
        recorder=LoggingRecorder(),
    )
    build_index(db_session, gateway, corpus=corpus)
    db_session.flush()
    small = QuestionSet(
        version="test",
        notice="",
        questions=(
            Question(
                id="q-cipro",
                question="What cautions apply to ciprofloxacin?",
                expects=("drug:ciprofloxacin",),
                category="drug",
                phrasing="name",
            ),
        ),
    )

    outcomes = run_grounding(db_session, gateway, small, top_k=5)

    assert len(outcomes) == 1
    assert outcomes[0].answered
    assert outcomes[0].citations == ("drug:ciprofloxacin",)
    assert outcomes[0].unsupported_numbers == ("999",)
    assert outcomes[0].correct


@dataclass(slots=True)
class _Answering:
    """A model that answers with a citation it was given and a dose it was not."""

    calls: list[Generation] = field(default_factory=list)

    @property
    def name(self) -> str:
        return "fake"

    def health(self) -> Health:
        return Health(backend=self.name, reachable=True, models=("fake-model",))

    def generate(self, request: Generation) -> Completion:
        self.calls.append(request)
        return Completion(
            text=json.dumps(
                {
                    "answered": True,
                    "answer": "Use 999 mg with caution.",
                    "citations": ["drug:ciprofloxacin"],
                }
            ),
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


def test_the_corpus_fixture_is_the_one_the_questions_were_written_against(corpus: Corpus):
    """A sanity check with teeth: if a passage kind disappears, several questions stop meaning anything."""
    assert set(corpus.counts) >= {
        "drug",
        "drug_class",
        "interaction",
        "lab_panel",
        "red_flag_rule",
        "condition",
        "urgency",
        "scoring",
    }
    assert isinstance(corpus.passages[0], Passage)

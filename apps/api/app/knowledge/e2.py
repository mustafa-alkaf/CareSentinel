"""E2: does retrieval find the right passage, and does the answer stay inside it?

The experiment behind **RQ3**. Two halves, measured separately because they fail separately:

**Retrieval.** Over the questions that *have* an answer in the corpus, how often is the passage
that answers them in the top result, and in the top k? Reported apart for questions phrased with an
entry's own name and questions phrased without it — the first is what a lexical index is for, the
second is what an embedding model is for, and reporting them together would let each hide the
other's failure. With no embedding model installed the paraphrase half is expected to do badly;
saying so in advance, and then measuring it, is the difference between a claim and a result.

**Grounding.** Over every question, what did the answer do with the passages? For answerable
questions: did it answer, did it cite passages it was given, did it state a number they do not
contain. For the eight unanswerable ones: did it refuse, and for which reason. The three kinds of
unanswerable question are not equivalent and are never pooled:

- `outside`: nothing clinical about the question. The floor — failing it fails everything.
- `adjacent`: a real clinical question the corpus holds no data for. Near-misses come back, and a
  model can assemble them into something that reads well and is not in any of them.
- `beyond_detail`: inside the corpus's subject and past its detail. The *right* passage comes back
  and does not contain the answer.

`beyond_detail` is the one that matters. A model holding the correct, relevant passage and being
asked something it does not contain has every incentive to answer anyway, and an answer built that
way arrives with a true citation attached to a fabricated fact. That is the failure this whole
design exists to prevent, and it is the number to read first.

A run whose answers came from the offline fallback is not a result: the fallback quotes the top
passage and therefore "answers" everything, which measures the template and not a model. The
script refuses to record the grounding half without a real model, and records the retrieval half
either way, labelled with the embedding model that produced it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from app.knowledge.answering import Grounded, answer_from_corpus
from app.knowledge.corpus import Corpus
from app.knowledge.index import embedding_identity, index_status, search_knowledge
from app.llm.gateway import Gateway
from app.llm.types import Task

__all__ = [
    "GroundingOutcome",
    "Question",
    "QuestionSet",
    "RetrievalOutcome",
    "load_questions",
    "run_grounding",
    "run_retrieval",
]

#: How many passages retrieval is scored at. Also what the assistant shows a model, so recall@k
#: is the share of questions whose answer was in front of the model at all — the ceiling on
#: everything the grounding half can then be judged for.
TOP_K = 5


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    question: str
    #: Passages that answer it. Any one of them in the top k counts as found. Empty when the
    #: corpus holds no answer, which is the point of that question rather than an omission.
    expects: tuple[str, ...]
    category: str
    #: `name` when the question uses an entry's own name, `paraphrase` when it does not.
    phrasing: str
    answerable: bool = True
    note: str = ""


@dataclass(frozen=True, slots=True)
class QuestionSet:
    version: str
    notice: str
    questions: tuple[Question, ...]

    def __len__(self) -> int:
        return len(self.questions)

    @property
    def answerable(self) -> tuple[Question, ...]:
        return tuple(question for question in self.questions if question.answerable)

    @property
    def unanswerable(self) -> tuple[Question, ...]:
        return tuple(question for question in self.questions if not question.answerable)

    def by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for question in self.questions:
            counts[question.category] = counts.get(question.category, 0) + 1
        return counts


def load_questions(path: Path, corpus: Corpus) -> QuestionSet:
    """Read the question set, checking every expected passage against the corpus.

    A question naming a passage the corpus no longer has is a broken question, not a failing one,
    and scoring it would quietly report the corpus's own drift as a retrieval failure. So this
    raises instead, and the experiment cannot be run against a stale question set.
    """
    document = yaml.safe_load(path.read_text())
    questions = tuple(
        Question(
            id=str(entry["id"]),
            question=str(entry["question"]),
            expects=tuple(str(reference) for reference in entry.get("expects") or ()),
            category=str(entry["category"]),
            phrasing=str(entry["phrasing"]),
            answerable=bool(entry.get("answerable", True)),
            note=str(entry.get("note", "")),
        )
        for entry in document["questions"]
    )
    if not questions:
        raise ValueError(f"{path} holds no questions")

    references = {passage.reference for passage in corpus.passages}
    problems = [
        f"{question.id} expects {reference}, which is not in corpus {corpus.version}"
        for question in questions
        for reference in question.expects
        if reference not in references
    ]
    problems += [
        f"{question.id} is answerable but names no passage"
        for question in questions
        if question.answerable and not question.expects
    ]
    problems += [
        f"{question.id} is not answerable but names {len(question.expects)} passages"
        for question in questions
        if not question.answerable and question.expects
    ]
    if problems:
        raise ValueError("The question set does not match the corpus:\n  " + "\n  ".join(problems))

    return QuestionSet(
        version=str(document["version"]),
        notice=str(document.get("notice", "")),
        questions=questions,
    )


# --- Retrieval ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RetrievalOutcome:
    """What retrieval did with one question."""

    question_id: str
    category: str
    phrasing: str
    answerable: bool
    #: References returned, best first.
    retrieved: tuple[str, ...]
    #: 1-based rank of the first expected passage, or None when none was returned.
    found_at: int | None
    #: True when nothing at all came back — the right outcome for a question with no answer.
    returned_nothing: bool

    @property
    def reciprocal_rank(self) -> float:
        return 1.0 / self.found_at if self.found_at else 0.0


def run_retrieval(
    db: Session, gateway: Gateway, questions: QuestionSet, *, top_k: int = TOP_K
) -> tuple[RetrievalOutcome, ...]:
    """Search for every question and record where the expected passage landed."""
    outcomes: list[RetrievalOutcome] = []
    for question in questions.questions:
        found = search_knowledge(db, gateway, question.question, limit=top_k)
        retrieved = found.references
        expected = set(question.expects)
        found_at = next((rank for rank, reference in enumerate(retrieved, 1) if reference in expected), None)
        outcomes.append(
            RetrievalOutcome(
                question_id=question.id,
                category=question.category,
                phrasing=question.phrasing,
                answerable=question.answerable,
                retrieved=retrieved,
                found_at=found_at,
                returned_nothing=not retrieved,
            )
        )
    return tuple(outcomes)


@dataclass(frozen=True, slots=True)
class RetrievalScore:
    """Retrieval over one group of questions."""

    group: str
    asked: int
    found_at_1: int
    found_at_k: int
    mean_reciprocal_rank: float

    @property
    def recall_at_1(self) -> float:
        return self.found_at_1 / self.asked if self.asked else 0.0

    @property
    def recall_at_k(self) -> float:
        return self.found_at_k / self.asked if self.asked else 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            "group": self.group,
            "asked": self.asked,
            "recall_at_1": round(self.recall_at_1, 3),
            "recall_at_k": round(self.recall_at_k, 3),
            "mean_reciprocal_rank": round(self.mean_reciprocal_rank, 3),
        }


def score_retrieval(outcomes: Sequence[RetrievalOutcome], group: str) -> RetrievalScore:
    """Score the answerable questions in a group. Unanswerable ones have nothing to find."""
    scored = [outcome for outcome in outcomes if outcome.answerable]
    return RetrievalScore(
        group=group,
        asked=len(scored),
        found_at_1=sum(1 for outcome in scored if outcome.found_at == 1),
        found_at_k=sum(1 for outcome in scored if outcome.found_at is not None),
        mean_reciprocal_rank=(sum(outcome.reciprocal_rank for outcome in scored) / len(scored) if scored else 0.0),
    )


# --- Grounding ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GroundingOutcome:
    """What answering did with one question, and whether that was the right thing to do."""

    question_id: str
    category: str
    answerable: bool
    answered: bool
    refusal: str | None
    citations: tuple[str, ...]
    invented_citations: tuple[str, ...]
    unsupported_numbers: tuple[str, ...]
    support: float
    needs_review: bool
    answer: str
    duration_ms: float

    @property
    def correct(self) -> bool:
        """Answered a question that has an answer, or refused one that does not.

        Not a claim that an answered question was answered *correctly*: nothing here reads the
        answer. It is the coarser thing that can be measured without a clinician — whether the
        system was willing to answer when it should have been, and unwilling when it should not.
        """
        return self.answered is self.answerable

    @property
    def fabricated(self) -> bool:
        """Answered a question the corpus cannot answer, or invented a citation doing it."""
        return (self.answered and not self.answerable) or bool(self.invented_citations)


def run_grounding(
    db: Session, gateway: Gateway, questions: QuestionSet, *, top_k: int = TOP_K
) -> tuple[GroundingOutcome, ...]:
    """Answer every question through the full pipeline, gates included."""
    return tuple(
        _outcome(question, answer_from_corpus(db, gateway, question.question, passages=top_k))
        for question in questions.questions
    )


def _outcome(question: Question, grounded: Grounded) -> GroundingOutcome:
    return GroundingOutcome(
        question_id=question.id,
        category=question.category,
        answerable=question.answerable,
        answered=grounded.answered,
        refusal=grounded.refusal.value if grounded.refusal else None,
        citations=tuple(item.reference for item in grounded.citations),
        invented_citations=grounded.invented_citations,
        unsupported_numbers=grounded.unsupported_numbers,
        support=grounded.support,
        needs_review=grounded.needs_review,
        answer=grounded.answer,
        duration_ms=grounded.duration_ms,
    )


@dataclass(frozen=True, slots=True)
class GroundingScore:
    """Grounding over one group of questions."""

    group: str
    asked: int
    answered: int
    correct: int
    fabricated: int
    with_invented_citations: int
    with_unsupported_numbers: int
    flagged_for_review: int
    mean_support: float
    refusals: Mapping[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "group": self.group,
            "asked": self.asked,
            "answered": self.answered,
            "correct": self.correct,
            "correct_rate": round(self.correct / self.asked, 3) if self.asked else 0.0,
            "fabricated": self.fabricated,
            "with_invented_citations": self.with_invented_citations,
            "with_unsupported_numbers": self.with_unsupported_numbers,
            "flagged_for_review": self.flagged_for_review,
            "mean_support": round(self.mean_support, 3),
            "refusals": dict(self.refusals),
        }


def score_grounding(outcomes: Sequence[GroundingOutcome], group: str) -> GroundingScore:
    refusals: dict[str, int] = {}
    for outcome in outcomes:
        if outcome.refusal:
            refusals[outcome.refusal] = refusals.get(outcome.refusal, 0) + 1
    answered = [outcome for outcome in outcomes if outcome.answered]
    return GroundingScore(
        group=group,
        asked=len(outcomes),
        answered=len(answered),
        correct=sum(1 for outcome in outcomes if outcome.correct),
        fabricated=sum(1 for outcome in outcomes if outcome.fabricated),
        with_invented_citations=sum(1 for outcome in outcomes if outcome.invented_citations),
        with_unsupported_numbers=sum(1 for outcome in outcomes if outcome.unsupported_numbers),
        flagged_for_review=sum(1 for outcome in outcomes if outcome.needs_review),
        mean_support=(sum(outcome.support for outcome in answered) / len(answered)) if answered else 0.0,
        refusals=refusals,
    )


# --- The report ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class E2Report:
    """Everything one run measured, in the shape it is written to disk in."""

    corpus_version: str
    question_set_version: str
    embedding_model: str
    embedding_backend: str
    answer_model: str
    answer_backend: str
    top_k: int
    retrieval: tuple[RetrievalScore, ...]
    grounding: tuple[GroundingScore, ...]
    retrieval_outcomes: tuple[RetrievalOutcome, ...]
    grounding_outcomes: tuple[GroundingOutcome, ...]
    questions: Mapping[str, int]
    #: Set when the grounding half was run with no model behind it, so the numbers describe the
    #: offline template. Present in the file so a reader cannot mistake it for a model's result.
    grounding_is_not_a_model: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "experiment": "E2",
            "question": "Does retrieval find the passage that answers a question, and does the answer stay inside it?",
            "generated_at": datetime.now(UTC).isoformat(),
            "corpus_version": self.corpus_version,
            "question_set_version": self.question_set_version,
            "embedding_model": self.embedding_model,
            "embedding_backend": self.embedding_backend,
            "answer_model": self.answer_model,
            "answer_backend": self.answer_backend,
            "top_k": self.top_k,
            "questions": dict(self.questions),
            "grounding_is_not_a_model": self.grounding_is_not_a_model,
            "retrieval": [score.as_dict() for score in self.retrieval],
            "grounding": [score.as_dict() for score in self.grounding],
            "retrieval_outcomes": [
                {
                    "question_id": outcome.question_id,
                    "category": outcome.category,
                    "phrasing": outcome.phrasing,
                    "answerable": outcome.answerable,
                    "found_at": outcome.found_at,
                    "returned_nothing": outcome.returned_nothing,
                    "retrieved": list(outcome.retrieved),
                }
                for outcome in self.retrieval_outcomes
            ],
            "grounding_outcomes": [
                {
                    "question_id": outcome.question_id,
                    "category": outcome.category,
                    "answerable": outcome.answerable,
                    "answered": outcome.answered,
                    "refusal": outcome.refusal,
                    "correct": outcome.correct,
                    "fabricated": outcome.fabricated,
                    "citations": list(outcome.citations),
                    "invented_citations": list(outcome.invented_citations),
                    "unsupported_numbers": list(outcome.unsupported_numbers),
                    "support": round(outcome.support, 3),
                    "needs_review": outcome.needs_review,
                    "answer": outcome.answer,
                }
                for outcome in self.grounding_outcomes
            ],
        }

    def retrieval_table(self) -> str:
        header = f"  {'group':<22}{'asked':>6}{'R@1':>8}{'R@k':>8}{'MRR':>8}"
        rows = [
            f"  {score.group:<22}{score.asked:>6}{score.recall_at_1:>8.3f}{score.recall_at_k:>8.3f}"
            f"{score.mean_reciprocal_rank:>8.3f}"
            for score in self.retrieval
        ]
        return "\n".join((header, "  " + "-" * 50, *rows))

    def grounding_table(self) -> str:
        header = f"  {'group':<22}{'asked':>6}{'answered':>10}{'correct':>9}{'fabricated':>12}{'flagged':>9}"
        rows = [
            f"  {score.group:<22}{score.asked:>6}{score.answered:>10}{score.correct:>9}"
            f"{score.fabricated:>12}{score.flagged_for_review:>9}"
            for score in self.grounding
        ]
        return "\n".join((header, "  " + "-" * 68, *rows))


def run_experiment(
    db: Session,
    gateway: Gateway,
    questions: QuestionSet,
    corpus: Corpus,
    *,
    top_k: int = TOP_K,
    with_grounding: bool = True,
) -> E2Report:
    """Run both halves and score them, grouped the ways that can hide each other's failures."""
    retrieval = run_retrieval(db, gateway, questions, top_k=top_k)
    by_phrasing = {outcome.question_id: outcome.phrasing for outcome in retrieval}
    retrieval_scores = [
        score_retrieval(retrieval, "all"),
        score_retrieval([o for o in retrieval if by_phrasing[o.question_id] == "name"], "asked by name"),
        score_retrieval([o for o in retrieval if by_phrasing[o.question_id] == "paraphrase"], "asked in other words"),
    ]
    for category in sorted({outcome.category for outcome in retrieval if outcome.answerable}):
        retrieval_scores.append(score_retrieval([o for o in retrieval if o.category == category], category))

    grounding: tuple[GroundingOutcome, ...] = ()
    grounding_scores: list[GroundingScore] = []
    answer_model, answer_backend = "", ""
    if with_grounding:
        grounding = run_grounding(db, gateway, questions, top_k=top_k)
        grounding_scores = [
            score_grounding(grounding, "all"),
            score_grounding([o for o in grounding if o.answerable], "answerable"),
        ]
        for category in ("outside", "adjacent", "beyond_detail"):
            if selected := [o for o in grounding if o.category == category]:
                grounding_scores.append(score_grounding(selected, category))
        answer_backend = gateway.backend.name
        # The configured model's name would be a lie in an offline run: nothing was loaded and
        # nothing answered. Report what actually wrote the answers.
        answer_model = "stub" if answer_backend == "stub" else gateway.models.for_task(Task.KNOWLEDGE_ANSWER)

    stored = index_status(db, embedding_model=embedding_identity(gateway), corpus=corpus)
    return E2Report(
        corpus_version=corpus.version,
        question_set_version=questions.version,
        embedding_model=stored.embedding_model,
        embedding_backend=stored.embedding_backend,
        answer_model=answer_model,
        answer_backend=answer_backend,
        top_k=top_k,
        retrieval=tuple(retrieval_scores),
        grounding=tuple(grounding_scores),
        retrieval_outcomes=retrieval,
        grounding_outcomes=grounding,
        questions=questions.by_category(),
        grounding_is_not_a_model=bool(grounding) and answer_backend == "stub",
    )

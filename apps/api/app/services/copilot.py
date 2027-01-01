"""The clinician copilot: one question, two kinds of source, one set of citations.

A doctor mid-consultation has two kinds of question and does not separate them. "Can she have
ciprofloxacin?" is a question about the formulary *and* about this patient's allergies, and an
answer from either half alone is wrong in a different way: the formulary half says tendon damage
and misses the penicillin allergy, the record half says penicillin and misses that ciprofloxacin
is not a penicillin.

So the copilot is given both: the corpus passages the question retrieves, and the rows of this
patient's record. They are deliberately the same kind of thing to it — text with a reference that
resolves — and the answer cites whichever it used, `drug:ciprofloxacin` beside `allergy:<id>`.

Three things are true of this module and of nothing else in the assistant:

**The record half never leaves the care relationship.** The facts are assembled from a patient the
caller has already been authorised for (ADR 0008); there is no path here that loads a record by id,
and none that searches across patients.

**A number attributed to the record must be in the record.** Where an answer cites any row of the
record, an unsupported number is refused rather than flagged — the argument from the pre-visit
summary, which applies to exactly the answers that half contributed to. Where an answer rests only
on the corpus, the same number is flagged, because refusing paraphrase there would refuse a
correct answer (ADR 0016).

**Retrieval finding nothing is not an empty answer.** A question the corpus cannot cover may still
be answerable entirely from the record — "what is she already taking?" retrieves nothing and is
fully answerable — so the corpus half being empty is not a refusal here, unlike in the reference
assistant where it is the whole source.
"""

import json
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.knowledge.answering import Cited, lexical_support, unsupported_numbers
from app.knowledge.index import Retrieved, search_knowledge
from app.llm.gateway import Gateway
from app.llm.stub import STUB_NOTICE, responder
from app.llm.types import Generation, LlmError, Message, Task
from app.models.identity import PatientProfile
from app.services.previsit import Fact, facts_for

logger = logging.getLogger(__name__)

__all__ = ["Answered", "CopilotAnswer", "Unanswered", "ask_about_patient"]

#: How many corpus passages the question retrieves. The record's own rows are added to these, so
#: the two halves together stay inside what a small model reliably attends to.
PASSAGES_SHOWN = 4

#: Below this share of the answer's wording appearing in its citations, it is flagged for review.
SUPPORT_WARNING = 0.5

SYSTEM_PROMPT = """You answer a clinician's question about the patient in front of them, using \
only the sources you are given. You do not decide anything and you do not prescribe.

You have two kinds of source and they are both authoritative for different things:
- RECORD sources are rows of this patient's own record: their allergies, medicines, problems, \
results and recent visits. They are the only source for anything about this patient.
- REFERENCE sources are the clinic's reference data: the formulary, the laboratory catalogue, the \
red-flag rules. They are the only source for anything general.

Rules you must follow:
- Use only the sources below. Your own knowledge does not count, and neither does anything you \
remember about medicine.
- Put the reference of every source you used in "citations", exactly as it is written after \
SOURCE. Cite nothing you did not use, and never invent a reference.
- If the sources do not answer the question, set "answered" to false and say what is missing. \
That is a correct and useful answer, and it is better than a plausible one.
- Never state a number — a dose, a result, a threshold — that does not appear in a source you \
cite. Copy numbers exactly as they are written.
- Answer in two or three sentences. A clinician is reading this with a patient in the room.
- Say what the sources say. Do not recommend, do not reassure, and do not decide."""


class CopilotAnswer(BaseModel):
    """The shape a model must answer in. Its JSON Schema constrains the model's decoding."""

    answered: bool = Field(description="False if the sources do not answer the question")
    answer: str = Field(description="The answer, or what the sources are missing", max_length=2000)
    citations: list[str] = Field(default_factory=list, description="References of the sources used, exactly as given")


class Unanswered(StrEnum):
    """Why no answer is shown. Each is a different thing to tell the clinician."""

    #: Neither the corpus nor the record has anything to answer from. No model was called.
    NO_SOURCES = "no_sources"
    #: The model said so itself: the sources do not answer the question.
    NOT_IN_SOURCES = "not_in_sources"
    #: It cited nothing it was given.
    UNSUPPORTED = "unsupported"
    #: It stated a number no record it cited contains, in an answer resting on the record.
    INVENTED_A_NUMBER = "invented_a_number"
    #: The model could not be reached, or never produced a valid answer.
    MODEL_FAILED = "model_failed"


@dataclass(frozen=True, slots=True)
class Answered:
    """An answer about one patient, and everything needed to judge it."""

    question: str
    answer: str
    answered: bool
    unanswered: Unanswered | None
    #: The record rows the answer cites.
    record: tuple[Fact, ...]
    #: The corpus passages the answer cites.
    reference: tuple[Retrieved, ...]
    #: Every source the model was shown, cited or not, as references.
    shown: tuple[str, ...]
    invented_citations: tuple[str, ...]
    unsupported_numbers: tuple[str, ...]
    support: float
    corpus_version: str
    backend: str
    model: str
    duration_ms: float

    @property
    def rests_on_the_record(self) -> bool:
        return bool(self.record)

    @property
    def needs_review(self) -> bool:
        return (self.answered and bool(self.unsupported_numbers)) or self._weakly_supported

    @property
    def _weakly_supported(self) -> bool:
        return self.answered and self.backend != "stub" and self.support < SUPPORT_WARNING

    @property
    def warnings(self) -> tuple[str, ...]:
        messages: list[str] = []
        if self.unanswered is Unanswered.INVENTED_A_NUMBER:
            listed = ", ".join(self.unsupported_numbers)
            messages.append(
                f"An answer was drafted and not shown: it stated {listed} about this patient, "
                "which appears in none of the records it cited."
            )
        if self.answered and self.unsupported_numbers:
            listed = ", ".join(self.unsupported_numbers)
            messages.append(
                f"This answer states {listed}, which appears in none of the sources it cites. "
                "Check them before acting on any figure here."
            )
        if self._weakly_supported:
            messages.append(
                "Much of this answer's wording is not in the sources it cites, so it may be "
                "restating them loosely. They are shown below."
            )
        if self.backend == "stub":
            messages.append(
                "No language model is installed, so no answer was written. The sources the "
                f"question matched are shown below and are the real entries they cite. {STUB_NOTICE}"
            )
        return tuple(messages)


def ask_about_patient(
    db: Session,
    gateway: Gateway | None,
    patient: PatientProfile,
    question: str,
    *,
    passages: int = PASSAGES_SHOWN,
    today: date | None = None,
) -> Answered:
    """Answer a question from the corpus and this patient's record together.

    Never raises for a missing index: a question the corpus cannot be searched for is still
    answerable from the record, and refusing the whole question because the corpus is not embedded
    would refuse the half that needs no embedding.
    """
    started = time.perf_counter()
    text = " ".join(question.split())
    record = facts_for(db, patient, today=today)
    found = _retrieved(db, gateway, text, passages)
    sources: list[Cited] = [*record, *(item.passage for item in found)]
    given: dict[str, Cited] = {fact.reference: fact for fact in record}
    given.update({item.passage.reference: item.passage for item in found})
    by_reference = {item.passage.reference: item for item in found}
    shown = tuple(given)

    def without(
        reason: Unanswered, *, answer: str = "", backend: str = "", model: str = "", numbers: Sequence[str] = ()
    ) -> Answered:
        return Answered(
            question=text,
            answer=answer,
            answered=False,
            unanswered=reason,
            record=(),
            reference=(),
            shown=shown,
            invented_citations=(),
            unsupported_numbers=tuple(numbers),
            support=0.0,
            corpus_version="",
            backend=backend,
            model=model,
            duration_ms=(time.perf_counter() - started) * 1000,
        )

    if not sources:
        return without(Unanswered.NO_SOURCES)
    if gateway is None:
        return without(Unanswered.MODEL_FAILED, backend="stub")

    try:
        reply = gateway.ask(
            Task.COPILOT_ANSWER,
            (Message("system", SYSTEM_PROMPT), Message("user", _prompt(text, record, found))),
            CopilotAnswer,
            max_tokens=500,
        )
    except LlmError as error:
        logger.warning("copilot_did_not_answer", extra={"code": error.code}, exc_info=True)
        return without(Unanswered.MODEL_FAILED, backend="stub")

    backend, model = reply.completion.backend, reply.completion.model
    answer = " ".join(reply.value.answer.split())
    cited = [given[reference] for reference in dict.fromkeys(reply.value.citations) if reference in given]
    invented = tuple(reference for reference in reply.value.citations if reference not in given)
    rows = tuple(item for item in cited if isinstance(item, Fact))
    passages_cited = tuple(
        by_reference[item.reference] for item in cited if not isinstance(item, Fact) and item.reference in by_reference
    )
    numbers = unsupported_numbers(answer, cited)

    if not reply.value.answered:
        return without(Unanswered.NOT_IN_SOURCES, answer=answer, backend=backend, model=model)
    if not cited:
        return without(Unanswered.UNSUPPORTED, backend=backend, model=model)
    if numbers and rows:
        # The answer says something about this patient and states a figure their record does not
        # hold. There is no reading of that which is safe to show beside their name.
        logger.warning("copilot_invented_a_number", extra={"numbers": list(numbers)})
        return without(Unanswered.INVENTED_A_NUMBER, backend=backend, model=model, numbers=numbers)

    return Answered(
        question=text,
        answer=answer,
        answered=True,
        unanswered=None,
        record=rows,
        reference=passages_cited,
        shown=shown,
        invented_citations=invented,
        unsupported_numbers=numbers,
        support=lexical_support(answer, text, cited),
        corpus_version=found[0].passage.source_version if found else "",
        backend=backend,
        model=model,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def _retrieved(db: Session, gateway: Gateway | None, question: str, limit: int) -> tuple[Retrieved, ...]:
    """The corpus half, or nothing. A corpus that is not embedded is not an error here."""
    if gateway is None:
        return ()
    try:
        return search_knowledge(db, gateway, question, limit=limit).results
    except LookupError:
        logger.info("copilot_without_corpus", extra={"reason": "nothing indexed"})
        return ()


def _prompt(question: str, record: Sequence[Fact], found: Sequence[Retrieved]) -> str:
    """Record rows first, then reference passages, then the question.

    The record comes first deliberately: it is the half that is about *this* patient, and a small
    model attends to the start of its context best. Both halves use the same marker, because to the
    model they are the same kind of thing — text under a reference it must cite to use.
    """
    blocks = [f"SOURCE {fact.reference} (RECORD)\n{fact.text}\nEND SOURCE" for fact in record] + [
        f"SOURCE {item.passage.reference} (REFERENCE)\n{item.passage.text}\nEND SOURCE" for item in found
    ]
    return "\n\n".join(blocks) + f"\n\nQUESTION: {question}"


@responder(Task.COPILOT_ANSWER)
def _offline_answer(_: Generation) -> str:
    """With no model installed, answer nothing and let the sources speak.

    Unlike a reference question, there is no single passage to quote: an answer here is usually the
    join of a record row and a corpus entry, and a template cannot make that join. The sources the
    question matched are returned and labelled, which is the honest half of the answer.
    """
    return json.dumps({"answered": False, "answer": "", "citations": []})

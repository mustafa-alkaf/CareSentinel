"""Answering a question from the corpus, and checking the answer against it.

A model asked a clinical question will answer it. The question is never whether it *will* — it is
whether the answer is something the corpus actually says, and whether anyone can tell. So an answer
here is not text: it is text plus the passages it claims to rest on, plus what checking those
claims found.

Four gates, in order, each refusing rather than softening:

1. **Retrieval.** No passage above the relevance floor means no model call at all. A question the
   corpus does not cover is answered "not in the corpus" by the retriever, before a model gets the
   chance to write something plausible about it.
2. **Shape.** The answer must validate against `GroundedAnswer` — an answer, whether it was
   answerable, and the references used. The gateway enforces that and repairs once (ADR 0014).
3. **Citations.** Every reference the model cites must be one of the passages it was given. An
   invented reference is dropped; an answer whose citations were *all* invented is refused, not
   shown with the bad ones quietly removed.
4. **Numbers.** Every number in the answer is checked against the cited passages. A dose or a
   threshold that appears in no passage is the hallucination that matters most in this domain, and
   it is the one a reader cannot catch without the passages in front of them.

The fourth gate warns rather than refuses, and so does the lexical support measure beside it. Both
are reported on every answer and recorded by E2; neither can be a refusal without also refusing
legitimate paraphrase, and an assistant that refuses paraphrase is an assistant nobody uses.

What this module does **not** do is claim the answer is true. It claims the answer cites passages
that exist, says nothing numerically that those passages do not, and is shown beside them.
"""

import json
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.knowledge.index import MIN_COSINE, Retrieved, SearchResult, search_knowledge, terms
from app.llm.gateway import Gateway
from app.llm.stub import STUB_NOTICE, responder
from app.llm.types import Generation, LlmError, Message, Task

logger = logging.getLogger(__name__)

__all__ = ["Cited", "Grounded", "GroundedAnswer", "Refusal", "answer_from_corpus"]

#: How many passages a model is shown. Enough for an answer to draw on more than one entry;
#: few enough that the passages stay in the part of the context a small model attends to.
PASSAGES_SHOWN = 5

#: Below this share of the answer's content words appearing in its cited passages, the answer is
#: flagged for review. Not a refusal: a good paraphrase scores lower than a bad copy, so this
#: measures how *verifiable* an answer is, not how correct. E2 reports it per answer and is what
#: would justify moving the number.
SUPPORT_WARNING = 0.6

#: Numbers that say nothing clinical and would only create noise if checked: a passage that lists
#: three cautions does not have to contain the digit 3 for "three cautions" to be supported.
_HARMLESS_NUMBERS = frozenset({"0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"})

_NUMBER = re.compile(r"\d+(?:\.\d+)?")


class Cited(Protocol):
    """Anything an answer may rest on: a corpus passage, a row of a patient's record, a rule.

    Two things make something citable, and they are the whole protocol. It has a **reference** that
    resolves, so a claim can be traced back to it, and it has **words**, so a claim can be checked
    against it. Stating that here rather than in each feature is what lets one grounding discipline
    cover the reference assistant, the triage explanation, the pre-visit summary and the copilot —
    including an answer that cites a corpus passage and a patient's allergy in the same sentence.
    """

    @property
    def reference(self) -> str: ...

    @property
    def text(self) -> str: ...


SYSTEM_PROMPT = """You are CareSentinel's clinical reference assistant. You answer a clinician's \
question using only the passages you are given.

Rules you must follow:
- Use only the passages below. You have no other source, and your own knowledge does not count.
- If the passages do not contain the answer, set "answered" to false and say in "answer" what is \
missing. Do not answer from general knowledge. Saying the reference data does not cover something \
is a correct and useful answer.
- Put the reference of every passage you used in "citations", exactly as it is written after \
PASSAGE. Cite nothing you did not use, and never invent a reference.
- Never state a dose, a threshold or any other number that does not appear in the passages you \
cite.
- Be brief: a clinician is reading this between patients. Two or three sentences is usually enough.
- This is reference information for a clinician, not advice for a patient, and not a decision."""


class GroundedAnswer(BaseModel):
    """The shape a model must answer in. Its JSON Schema constrains the model's decoding."""

    answered: bool = Field(description="False if the passages do not contain the answer")
    answer: str = Field(description="The answer, or what the passages are missing", max_length=4000)
    citations: list[str] = Field(default_factory=list, description="References of the passages used, exactly as given")


class Refusal(StrEnum):
    """Why an answer was not given. Each is a different thing to tell the clinician."""

    #: The corpus has nothing above the relevance floor. No model was called.
    NOT_IN_CORPUS = "not_in_corpus"
    #: The model said so itself: the passages do not contain the answer.
    NOT_IN_PASSAGES = "not_in_passages"
    #: The model answered but cited nothing, or cited only references it invented.
    UNSUPPORTED = "unsupported"
    #: The model could not be reached, or could not produce a valid answer.
    MODEL_FAILED = "model_failed"


@dataclass(frozen=True, slots=True)
class Grounded:
    """An answer and everything needed to judge it."""

    question: str
    answer: str
    #: False when no answer was given; `refusal` then says why.
    answered: bool
    refusal: Refusal | None
    #: The passages the answer cites, in the order the model cited them.
    citations: tuple[Retrieved, ...]
    #: Everything retrieval offered, cited or not — what the model was actually shown.
    shown: tuple[Retrieved, ...]
    #: References the model cited that it was never given. Always empty in an answer that is
    #: shown; non-empty only alongside a refusal, where it is the reason.
    invented_citations: tuple[str, ...]
    #: Numbers in the answer that appear in none of the cited passages.
    unsupported_numbers: tuple[str, ...]
    #: Share of the answer's content words that appear in the cited passages, 0 to 1.
    support: float
    corpus_version: str
    embedding_model: str
    #: `stub` means no model wrote this and no model found the passages.
    backend: str
    model: str
    duration_ms: float

    @property
    def is_real(self) -> bool:
        """Did a language model write this answer?"""
        return self.backend != "stub"

    @property
    def from_offline_template(self) -> bool:
        """Was this assembled from a template because no model was installed?

        False for a refusal that never reached a model: retrieval finding nothing is retrieval's
        answer, and saying "no model is installed" about it would blame the wrong thing.
        """
        return not self.is_real and self.refusal not in (Refusal.NOT_IN_CORPUS, Refusal.MODEL_FAILED)

    @property
    def needs_review(self) -> bool:
        """Is there a reason to read the passages before trusting the answer?"""
        return bool(self.unsupported_numbers) or self._weakly_supported

    @property
    def _weakly_supported(self) -> bool:
        """Low support, but only where it means something.

        The offline answer is a quotation, so its wording comes from the passage by construction;
        what scores as unsupported is the sentence explaining that it is a quotation. Measuring it
        is still worth doing -- E2 reports it -- but warning on it would be warning about the
        disclaimer.
        """
        return self.answered and self.is_real and self.support < SUPPORT_WARNING

    @property
    def warnings(self) -> tuple[str, ...]:
        """What to show beside the answer, in the words a clinician should read."""
        messages: list[str] = []
        if self.unsupported_numbers:
            listed = ", ".join(self.unsupported_numbers)
            messages.append(
                f"This answer states {listed}, which appears in none of the passages it cites. "
                "Check the passages before acting on any figure here."
            )
        if self._weakly_supported:
            messages.append(
                "Much of this answer's wording is not in the passages it cites, so it may be "
                "restating them loosely. The passages are shown below."
            )
        if self.from_offline_template:
            messages.append(
                "No language model is installed, so this answer was assembled from the passages "
                "rather than written. It quotes the reference data and adds nothing to it."
            )
        return tuple(messages)


def answer_from_corpus(
    db: Session,
    gateway: Gateway,
    question: str,
    *,
    passages: int = PASSAGES_SHOWN,
    kinds: Sequence[str] | None = None,
    minimum_cosine: float = MIN_COSINE,
) -> Grounded:
    """Answer a question from the corpus, or refuse and say which gate refused it.

    Raises `LookupError` when nothing has been indexed — an operational fault, not an answer.
    """
    started = time.perf_counter()
    found = search_knowledge(db, gateway, question, limit=passages, kinds=kinds, minimum_cosine=minimum_cosine)

    if not found.results:
        return _refused(
            question,
            Refusal.NOT_IN_CORPUS,
            "CareSentinel's reference data does not cover this. Nothing in the formulary, the "
            "laboratory catalogue, the triage rules or the condition catalogue matches the question.",
            found=found,
            started=started,
            backend=found.embedding_backend,
            model=gateway.models.for_task(Task.KNOWLEDGE_ANSWER),
        )

    try:
        reply = gateway.ask(
            Task.KNOWLEDGE_ANSWER,
            (Message("system", SYSTEM_PROMPT), Message("user", _prompt(question, found.results))),
            GroundedAnswer,
        )
    except LlmError as error:
        logger.warning("knowledge_answer_failed", extra={"code": error.code}, exc_info=True)
        return _refused(
            question,
            Refusal.MODEL_FAILED,
            "The assistant could not produce an answer. The passages retrieved for the question "
            "are shown below and can be read directly.",
            found=found,
            started=started,
            backend=gateway.backend.name,
            model=gateway.models.for_task(Task.KNOWLEDGE_ANSWER),
        )

    value, completion = reply.value, reply.completion
    by_reference = {item.reference: item for item in found.results}
    cited: list[Retrieved] = []
    invented: list[str] = []
    for reference in value.citations:
        if (passage := by_reference.get(reference.strip())) is not None:
            if passage not in cited:
                cited.append(passage)
        elif reference.strip():
            invented.append(reference.strip())

    if not value.answered:
        return _refused(
            question,
            Refusal.NOT_IN_PASSAGES,
            value.answer.strip() or "The retrieved passages do not contain the answer to this question.",
            found=found,
            started=started,
            backend=completion.backend,
            model=completion.model,
        )

    if not cited:
        # Either it cited nothing, or everything it cited was invented. Both mean the same thing:
        # there is nothing to check the answer against, so there is nothing worth showing.
        logger.warning(
            "knowledge_answer_unsupported",
            extra={"invented": invented, "retrieved": [item.reference for item in found.results]},
        )
        return _refused(
            question,
            Refusal.UNSUPPORTED,
            "The assistant produced an answer that does not cite any of the reference passages, "
            "so it cannot be checked and is not being shown. The passages are below.",
            found=found,
            started=started,
            backend=completion.backend,
            model=completion.model,
            invented=tuple(invented),
        )

    answer = value.answer.strip()
    return Grounded(
        question=question,
        answer=answer,
        answered=True,
        refusal=None,
        citations=tuple(cited),
        shown=found.results,
        invented_citations=(),
        unsupported_numbers=unsupported_numbers(answer, [item.passage for item in cited]),
        support=lexical_support(answer, question, [item.passage for item in cited]),
        corpus_version=found.corpus_version,
        embedding_model=found.embedding_model,
        backend=completion.backend,
        model=completion.model,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def unsupported_numbers(answer: str, cited: Sequence[Cited]) -> tuple[str, ...]:
    """Numbers in the answer that appear in none of the cited passages.

    The check a reader cannot do without the passages in front of them, and the failure that
    matters most here: a wrong sentence about ciprofloxacin is recoverable, a wrong dose is not.
    Small counting numbers are ignored, because "three cautions" does not need a 3 in a passage.
    """
    source = " ".join(passage.text for passage in cited)
    present = set(_NUMBER.findall(source))
    unsupported = [
        number
        for number in dict.fromkeys(_NUMBER.findall(answer))
        if number not in present and number not in _HARMLESS_NUMBERS
    ]
    # A passage reading "500 mg" supports an answer saying "500mg"; one reading "0.5" does not
    # support "5". Matching on the digits as written, with the trailing zeros of a decimal
    # normalised, is as far as this goes — a looser rule would start excusing real mistakes.
    return tuple(number for number in unsupported if _normalised(number) not in {_normalised(p) for p in present})


def _normalised(number: str) -> str:
    return number.rstrip("0").rstrip(".") if "." in number else number


def lexical_support(answer: str, question: str, cited: Sequence[Cited]) -> float:
    """Share of the answer's own content words that appear in the passages it cites.

    Words from the question are excluded: an answer repeating the question back is not thereby
    supported by anything. This measures how checkable an answer is, not whether it is right —
    a faithful paraphrase scores lower than a copy, which is why it warns and never refuses.
    """
    from_question = set(terms(question))
    words = [word for word in terms(answer) if word not in from_question]
    if not words:
        return 0.0
    source = set()
    for passage in cited:
        source.update(terms(passage.text))
    return sum(1 for word in words if word in source) / len(words)


def _prompt(question: str, retrieved: Sequence[Retrieved]) -> str:
    """The passages, each under its own reference, then the question.

    The `PASSAGE <reference>` marker is the contract: it is what the model is told to cite and
    what the offline fallback reads to assemble an answer without a model.
    """
    blocks = [f"PASSAGE {item.reference}\n{item.passage.text}\nEND PASSAGE" for item in retrieved]
    return "\n\n".join((*blocks, f"QUESTION: {question.strip()}"))


def _refused(
    question: str,
    refusal: Refusal,
    message: str,
    *,
    found: SearchResult,
    started: float,
    backend: str,
    model: str,
    invented: tuple[str, ...] = (),
) -> Grounded:
    return Grounded(
        question=question,
        answer=message,
        answered=False,
        refusal=refusal,
        citations=(),
        shown=found.results,
        invented_citations=invented,
        unsupported_numbers=(),
        support=0.0,
        corpus_version=found.corpus_version,
        embedding_model=found.embedding_model,
        backend=backend,
        model=model,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


# --- Answering with no model at all ----------------------------------------------------------

#: The other half of `_prompt`'s contract. Defined beside it on purpose: the marker a model is
#: told to cite and the parser that reads it back must never drift apart.
_PASSAGE_BLOCK = re.compile(r"^PASSAGE (?P<reference>\S+)\n(?P<text>.*?)\nEND PASSAGE$", re.DOTALL | re.MULTILINE)

#: How much of a passage the offline answer quotes before trimming.
_QUOTE_LIMIT = 700


@responder(Task.KNOWLEDGE_ANSWER)
def _offline_answer(request: Generation) -> str:
    """The answer when no language model is installed: the best passage, quoted, and nothing more.

    This is not a model pretending to be absent — it is the feature degrading to what it can still
    do honestly. Retrieval works without a model, so the clinic still gets the right reference
    entry for its question, with its citation; what it does not get is an answer written for the
    question it asked. The text says so, and so does every layer above it.
    """
    # The messages, not `request.prompt`: that flattening prefixes each message with its role,
    # which pushes the first passage off the start of its line. Read against the prompt it skipped
    # the top-ranked passage and answered from the second -- silently, and with a valid citation.
    blocks = _PASSAGE_BLOCK.findall("\n\n".join(message.content for message in request.messages))
    if not blocks:
        return json.dumps(
            {
                "answered": False,
                "answer": f"No reference passages were available to answer from. {STUB_NOTICE}",
                "citations": [],
            }
        )
    reference, text = blocks[0]
    quoted = text.strip()
    if len(quoted) > _QUOTE_LIMIT:
        quoted = quoted[:_QUOTE_LIMIT].rsplit("\n", 1)[0].rstrip() + "\n…"
    return json.dumps(
        {
            "answered": True,
            "answer": (
                f"The closest entry in CareSentinel's reference data is quoted below. "
                f"It has not been read against the question, only matched to it. {STUB_NOTICE}\n\n{quoted}"
            ),
            "citations": [reference],
        }
    )

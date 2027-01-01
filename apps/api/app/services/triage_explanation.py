"""Explaining a triage decision that the explanation cannot change.

The decision is already made before this module runs: the red-flag rules and the classifier
produce a level by a written fusion rule (ADR 0013), and nothing here may move it. What is missing
at that point is a sentence a person can read. A
level and a rule id are not an explanation, and "Urgent: needs to be seen within 24 hours" with no
reason behind it is the kind of instruction people talk themselves out of following.

So a model is used for exactly one thing: putting the decision into plain words, from passages that
justify it. The difference from the reference assistant is where the passages come from. There,
a question is searched for and the best passages are hoped to be relevant. Here **the decision
names its own evidence**: the rules that fired are known, the conditions the classifier named are
known, and the urgency entry behind each one is known, so the passages are selected by reference
rather than retrieved. There is nothing to search and nothing to get wrong.

Four things cost the model its sentence, and in each case the reviewed text is shown instead:

1. **Disagreeing with the decision.** The model must restate the level it was given, in a field.
   Restating a different one is a contradiction, checked exactly rather than guessed at from
   wording, and its text is dropped.
2. **Reassuring anyone.** At urgent or emergency there is no form of "you are probably fine" that
   is correct, and someone who reads one may not come in. A short, explicit list of those phrases
   is refused outright.
3. **Naming a dose.** CareSentinel never gives dosing in an explanation, and none of the passages
   behind a triage decision contain one, so a dose here can only have been invented.
4. **Citing nothing it was given.** As everywhere else: an answer whose references do not resolve
   is not shown (ADR 0016).

Failing is cheap here, which is what makes the gates easy to set strictly. The rules' own advice is
reviewed text written for the person reading it, so dropping the model's sentence loses the plain
language and nothing else — unlike a refused reference answer, where there is nothing behind it.
"""

import json
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, Field

from app.knowledge.answering import lexical_support, unsupported_numbers
from app.knowledge.corpus import Corpus, Passage, get_corpus, slug
from app.llm.gateway import Gateway
from app.llm.stub import STUB_NOTICE, responder
from app.llm.types import Generation, LlmError, Message, Task
from app.models.assessment import UrgencyLevel
from app.services.triage import LEVEL_SUMMARY
from app.services.triage_pipeline import PipelineResult

logger = logging.getLogger(__name__)

__all__ = ["Explained", "TriageExplanation", "Withheld", "evidence_for", "explain_triage"]

#: The most passages a model is shown. A triage decision rests on few things — a rule or two and a
#: handful of conditions — and a long context is where a small model starts drifting.
EVIDENCE_SHOWN = 8

#: Below this share of the explanation's words appearing in its cited passages, it is flagged for
#: review. Reported, never enforced, for the reasons in ADR 0016.
SUPPORT_WARNING = 0.5

#: Phrases that tell somebody they do not need to be seen. At urgent or emergency none of them can
#: be correct, and a person who reads one may not come in, so they are refused rather than warned
#: about. Kept deliberately short: every entry is something no correct explanation would say.
REASSURANCE = (
    "nothing to worry about",
    "no need to worry",
    "nothing serious",
    "you are fine",
    "you're fine",
    "you are probably fine",
    "no need to be seen",
    "does not need to be seen",
    "no need to see a doctor",
    "manage this at home",
    "treat this at home",
    "self-care is enough",
    "wait and see",
)

#: Units that only appear in a dose. Thresholds a triage explanation legitimately states —
#: mmol/L, mmHg, °C, %, points, breaths, beats — are not here, so this denylist does not catch
#: them, and there is no reason for any of these to appear in an explanation at all.
_DOSE = re.compile(
    r"\b\d+(?:\.\d+)?\s*"
    r"(?:mg|mcg|\u00b5g|microgram|milligram|gram|ml|millilitre|milliliter|iu|units?"
    r"|tablets?|capsules?|puffs?|drops?)\b",
    re.IGNORECASE,
)

SYSTEM_PROMPT = """You explain a triage decision that has already been made. You do not make it, \
review it, or change it.

Rules you must follow:
- The decision and its level are given to you. Repeat that level back in the "level" field exactly \
as it was given. Never suggest a different one, and never imply the person needs to be seen less \
urgently than the decision says.
- Explain the decision using only the passages you are given. Put the reference of every passage \
you used in "citations", exactly as written after PASSAGE.
- Write for the person being triaged: short sentences, no jargon, no abbreviations. Three or four \
sentences at most.
- Say what to do, in the words the passages use. Never name a medicine or a dose.
- Conditions named in the passages are statistical possibilities from a symptom model, not a \
diagnosis. Say so if you mention any of them, and never say somebody has one.
- Never reassure. Do not say anything is probably nothing, probably fine, or can wait. You are \
not in a position to know that, and somebody who believes it may not seek help."""


class TriageExplanation(BaseModel):
    """The shape a model must answer in. Its JSON Schema constrains the model's decoding."""

    level: str = Field(description="The urgency level you were given, repeated back exactly")
    explanation: str = Field(description="The decision in plain words, for the person triaged", max_length=2000)
    citations: list[str] = Field(default_factory=list, description="References of the passages used, exactly as given")


class Withheld(StrEnum):
    """Why a model's explanation was not used. The reviewed advice is shown in its place."""

    #: Nothing in the corpus backs this decision, so no model was called at all. In practice this
    #: is an abstention or a fall-through to routine — a fired rule and a mapped condition both
    #: have passages — and for those the reviewed summary is already the whole truth.
    NO_EVIDENCE = "no_evidence"
    #: The model could not be reached, or never produced a valid answer.
    MODEL_FAILED = "model_failed"
    #: It cited nothing it was given.
    UNSUPPORTED = "unsupported"
    #: It restated a different level from the one it was explaining.
    DISAGREED_WITH_THE_DECISION = "disagreed_with_the_decision"
    #: It told somebody at urgent or emergency that they are probably fine.
    REASSURED = "reassured"
    #: It named a dose. Never correct here, and never sourced.
    NAMED_A_DOSE = "named_a_dose"


@dataclass(frozen=True, slots=True)
class Explained:
    """A triage decision, the words for it, and what checking those words found."""

    level: UrgencyLevel
    #: Which stage of the fusion rule set the level: red_flag, model, abstention, safety_net, default.
    decided_by: str
    #: What to show. Either the model's explanation or the reviewed summary and advice.
    explanation: str
    #: True when a model wrote the text above and it passed every gate.
    written_by_model: bool
    #: Why the model's text was not used, when it was not.
    withheld: Withheld | None
    #: The passages the explanation cites, in the order cited.
    citations: tuple[Passage, ...]
    #: Everything the model was shown, cited or not.
    shown: tuple[Passage, ...]
    #: References cited that were never given. Non-empty only with a `withheld` reason.
    invented_citations: tuple[str, ...]
    unsupported_numbers: tuple[str, ...]
    support: float
    corpus_version: str
    backend: str
    model: str
    duration_ms: float

    @property
    def needs_review(self) -> bool:
        return bool(self.unsupported_numbers) or self._weakly_supported

    @property
    def _weakly_supported(self) -> bool:
        return self.written_by_model and self.support < SUPPORT_WARNING

    @property
    def warnings(self) -> tuple[str, ...]:
        """What to show beside the explanation, in the words the reader should see."""
        messages: list[str] = []
        if self.unsupported_numbers:
            listed = ", ".join(self.unsupported_numbers)
            messages.append(
                f"This explanation states {listed}, which appears in none of the passages it "
                "cites. The decision itself does not depend on this text."
            )
        if self._weakly_supported:
            messages.append(
                "Much of the wording here is not in the passages it cites, so it may be "
                "restating them loosely. The passages are shown below."
            )
        if self.backend == "stub":
            messages.append(
                "No language model is installed, so this is the reviewed wording from the rules "
                "themselves rather than an explanation written for you. " + STUB_NOTICE
            )
        elif self.withheld is not None:
            messages.append(
                "An explanation was drafted and not used, so the reviewed wording from the rules "
                "is shown instead. The decision is unaffected."
            )
        return tuple(messages)


def evidence_for(result: PipelineResult, corpus: Corpus | None = None) -> tuple[Passage, ...]:
    """The passages that justify this decision, named by the decision itself.

    Fired rules first, because they are what decided it; then the conditions in the differential
    with the urgency entry for each, because between them they are why the level is what it is.
    When safety-netting raised the level, the unanswered emergency rules are the reason and are
    included. Nothing here is searched for, so nothing here can be irrelevant.
    """
    references: list[str] = []
    if result.red_flags is not None:
        fired = result.red_flags.fired
        references.extend(f"red_flag_rule:{outcome.rule.id}" for outcome in fired)
        if any(outcome.rule.category == "early_warning" for outcome in fired):
            references.append("scoring:news2")
        if result.safety_netted:
            references.extend(
                f"red_flag_rule:{outcome.rule.id}"
                for outcome in result.red_flags.undecided
                if outcome.rule.level is UrgencyLevel.EMERGENCY
            )
    for candidate, level in result.differential:
        handle = slug(candidate.label)
        # The urgency entry before the description: it is the one that says how soon, which is
        # what is being explained. The description says what the condition is, which is context.
        references.extend([f"urgency:{handle}", f"condition:{handle}"] if level is not None else [])
    return (corpus or get_corpus()).select(references)[:EVIDENCE_SHOWN]


def explain_triage(
    result: PipelineResult,
    *,
    gateway: Gateway | None = None,
    corpus: Corpus | None = None,
    evidence: Sequence[Passage] | None = None,
) -> Explained:
    """Put a decided triage level into plain words, or show the reviewed wording instead.

    Never raises and never changes the level. Without a gateway, or with one that fails, the
    reviewed summary and advice are returned and labelled as such.
    """
    started = time.perf_counter()
    passages = tuple(evidence) if evidence is not None else evidence_for(result, corpus)
    version = (corpus or get_corpus()).version

    def fallback(withheld: Withheld, *, backend: str = "", model: str = "") -> Explained:
        return _reviewed(result, passages, withheld, version=version, backend=backend, model=model, started=started)

    if not passages:
        return fallback(Withheld.NO_EVIDENCE)
    if gateway is None:
        return fallback(Withheld.MODEL_FAILED, backend="stub")

    try:
        reply = gateway.ask(
            Task.TRIAGE_EXPLANATION,
            (Message("system", SYSTEM_PROMPT), Message("user", _prompt(result, passages))),
            TriageExplanation,
            max_tokens=500,
        )
    except LlmError as error:
        logger.warning("triage_not_explained", extra={"code": error.code}, exc_info=True)
        return fallback(Withheld.MODEL_FAILED, backend="stub")

    backend, model = reply.completion.backend, reply.completion.model
    text = " ".join(reply.value.explanation.split())
    given = {passage.reference: passage for passage in passages}
    cited = tuple(given[reference] for reference in dict.fromkeys(reply.value.citations) if reference in given)
    invented = tuple(reference for reference in reply.value.citations if reference not in given)

    if reply.value.level.strip().lower() != result.level.value:
        logger.warning("explanation_disagreed", extra={"said": reply.value.level, "decided": result.level.value})
        return fallback(Withheld.DISAGREED_WITH_THE_DECISION, backend=backend, model=model)
    if result.level in (UrgencyLevel.URGENT, UrgencyLevel.EMERGENCY) and reassurance_in(text):
        logger.warning("explanation_reassured", extra={"level": result.level.value})
        return fallback(Withheld.REASSURED, backend=backend, model=model)
    if _DOSE.search(text):
        logger.warning("explanation_named_a_dose")
        return fallback(Withheld.NAMED_A_DOSE, backend=backend, model=model)
    if not cited:
        return _explained(
            result,
            text="",
            passages=passages,
            cited=(),
            invented=invented,
            withheld=Withheld.UNSUPPORTED,
            version=version,
            backend=backend,
            model=model,
            started=started,
        )

    return _explained(
        result,
        text=text,
        passages=passages,
        cited=cited,
        invented=invented,
        withheld=None,
        version=version,
        backend=backend,
        model=model,
        started=started,
    )


def reassurance_in(text: str) -> tuple[str, ...]:
    """Phrases in the text that tell somebody they need not be seen."""
    lowered = " ".join(text.lower().split())
    return tuple(phrase for phrase in REASSURANCE if phrase in lowered)


def _explained(
    result: PipelineResult,
    *,
    text: str,
    passages: Sequence[Passage],
    cited: Sequence[Passage],
    invented: Sequence[str],
    withheld: Withheld | None,
    version: str,
    backend: str,
    model: str,
    started: float,
) -> Explained:
    shown = text if withheld is None else _reviewed_text(result)
    return Explained(
        level=result.level,
        decided_by=result.decided_by,
        explanation=shown,
        written_by_model=withheld is None,
        withheld=withheld,
        # A withheld explanation still cites something: the reviewed text shown in its place is
        # assembled from the rules that fired, and those passages are its source.
        citations=(
            tuple(cited)
            if withheld is None
            else tuple(passage for passage in passages if passage.kind == "red_flag_rule")
        ),
        shown=tuple(passages),
        invented_citations=tuple(invented),
        unsupported_numbers=unsupported_numbers(text, cited) if withheld is None else (),
        support=lexical_support(text, "", cited) if withheld is None else 0.0,
        corpus_version=version,
        backend=backend,
        model=model,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def _reviewed(
    result: PipelineResult,
    passages: Sequence[Passage],
    withheld: Withheld,
    *,
    version: str,
    backend: str,
    model: str,
    started: float,
) -> Explained:
    return _explained(
        result,
        text="",
        passages=passages,
        cited=(),
        invented=(),
        withheld=withheld,
        version=version,
        backend=backend,
        model=model,
        started=started,
    )


def _reviewed_text(result: PipelineResult) -> str:
    """The decision in its own reviewed words: the fusion rule's summary, then what to do.

    This is not a degraded explanation, it is the authored one. Every sentence in it was written
    to be read by the person it is about — which is why dropping a model's sentence costs so
    little, and why these gates can be set as strictly as they are.
    """
    summary = result.summary()
    headline = LEVEL_SUMMARY.get(result.level, result.level.value.title())
    # The red-flag summary already opens with the headline; the model-decided ones do not.
    lines = [summary] if summary.startswith(headline) else [headline, summary]
    if result.red_flags is not None:
        lines.extend(outcome.rule.advice for outcome in result.red_flags.fired)
    return " ".join(dict.fromkeys(line.strip() for line in lines if line.strip()))


def _prompt(result: PipelineResult, passages: Sequence[Passage]) -> str:
    """The decision, then the passages behind it. The same marker format as everywhere else."""
    lines = [
        f"DECISION: {result.level.value}",
        f"WHICH MEANS: {LEVEL_SUMMARY.get(result.level, '')}",
        f"DECIDED BY: {result.decided_by}",
        f"SUMMARY: {result.summary()}",
    ]
    if result.red_flags is not None and result.red_flags.fired:
        fired = ", ".join(outcome.rule.title for outcome in result.red_flags.fired)
        lines.append(f"RULES THAT FIRED: {fired}")
    if result.differential:
        listed = ", ".join(f"{candidate.label} ({candidate.probability:.0%})" for candidate, _ in result.differential)
        lines.append(f"POSSIBILITIES FROM THE SYMPTOM MODEL, NOT A DIAGNOSIS: {listed}")
    body = "\n\n".join(f"PASSAGE {passage.reference}\n{passage.text}\nEND PASSAGE" for passage in passages)
    return "\n".join(lines) + "\n\n" + body + "\n\nExplain this decision to the person it is about."


@responder(Task.TRIAGE_EXPLANATION)
def _offline_explanation(request: Generation) -> str:
    """With no model installed, answer in a shape that is deliberately withheld as unsupported.

    The offline answer cites nothing, so the gate above drops it and the reviewed wording is shown
    — which is the right outcome and is reached by the ordinary path rather than by a special case
    for the stub. An invented sentence here would be a sentence nobody wrote.
    """
    # The messages, not `prompt`: that prefixes each message with its role, which would push
    # DECISION off the start of its line and leave this agreeing with nothing.
    body = "\n\n".join(message.content for message in request.messages)
    decided = re.search(r"^DECISION: (?P<level>\S+)$", body, re.MULTILINE)
    return json.dumps({"level": decided.group("level") if decided else "", "explanation": "", "citations": []})

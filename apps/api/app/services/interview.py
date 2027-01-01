"""The adaptive symptom interview: what to ask next, and who decides.

Someone describes a problem in their own words, and the system asks a short series of questions
that narrow it down. Two decisions shape everything here, and both are about keeping a language
model away from the parts where it could do harm.

**The model does not choose what to ask.** The red-flag engine does. `triage.assess` already
returns, for every rule it could not decide, the facts that would decide it, ordered by the
urgency of the rule waiting on the answer, then by whether that rule is already part-way matched,
then by how many rules the answer would unblock (ADR 0012). That ordering is reviewed, deterministic
and replayable; a model asked to pick the next question would be none of those, and a question set
that drifts is a rule set that drifts.

**The model does not word the question either.** Every question in
[`red-flags.yaml`](../../../data/triage/red-flags.yaml) is already written for the person answering
it — "Are you too breathless to finish a sentence?" — and those words are what the rule was reviewed
against. A model rephrasing them would quietly change what the rule means: "are you quite
breathless?" is a different question with the same rule behind it. So the question is shown
verbatim, and the model may add at most one sentence of acknowledgement before it, which is checked
for not containing a question mark. It can be warm. It cannot ask anything.

What the model *is* for is the opening: turning "I've had a crushing pain in my chest for half an
hour and I feel sick" into the vocabulary the rules speak. Even there it is fenced — a name it
returns that is not in the rule set's vocabulary is dropped and reported, never guessed at.

**There is no interview session on the server.** Each turn carries the whole transcript, and the
next question is a pure function of it. An interview is therefore reproducible from its transcript
alone, which is what lets one be replayed in a test or an experiment, and means a half-finished
interview cannot be left behind in a table to expire.

Three things stop an interview: an emergency rule firing — nobody with a possible heart attack
should be asked eight more questions — running out of questions that could still change the answer,
or reaching the cap. Only the middle one earns `history_is_complete`, which turns every unasked
symptom from unknown into absent: an interview cut short has not taken a complete history and must
not claim to have.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel, Field

from app.llm.gateway import Gateway
from app.llm.stub import STUB_NOTICE, responder
from app.llm.types import Generation, LlmError, Message, Task
from app.ml.artifacts import symptom_columns
from app.models.assessment import UrgencyLevel
from app.services.symptom_vocabulary import Vocabulary, get_vocabulary, vocabulary_of
from app.services.triage import Question, RedFlagAssessment, assess
from app.services.triage_rules import Presentation, Ruleset, get_ruleset

logger = logging.getLogger(__name__)

__all__ = [
    "Answer",
    "Audience",
    "Extraction",
    "InterviewTurn",
    "Reply",
    "StopReason",
    "Transcript",
    "extract_complaint",
    "given_extraction",
    "next_turn",
    "vocabulary",
]

#: The most questions one interview will ask. Chosen for the person answering them, not for the
#: rules: past about ten, a worried person stops answering carefully, and an interview whose later
#: answers are unreliable is worse than a shorter one that says it is incomplete.
MAX_QUESTIONS = 10

#: A complaint longer than this is truncated before it reaches a model. Long enough for anyone to
#: describe a problem; short enough that a pasted document cannot become the prompt.
MAX_COMPLAINT_CHARACTERS = 2000


class Answer(StrEnum):
    """What a person can say to a yes/no question.

    `UNSURE` is not a missing answer: it is an answer, and it is the honest one for "is your
    breathing worse than usual?" from somebody who has never thought about it. The rule it was
    blocking stays unknown and is reported as unknown, and the question is not asked again.
    """

    YES = "yes"
    NO = "no"
    UNSURE = "unsure"


class Audience(StrEnum):
    """Who is answering, which decides what may be asked at all.

    The first version of this asked a patient, as its opening question, to record their own
    systolic blood pressure — because the rules genuinely do want it and the ordering genuinely
    does rank it highly. Somebody frightened at home has no cuff. A question nobody can answer is
    not a question; it is a dead end that costs one of the ten.

    Facts are asked of both: "do you take a blood-thinning medicine such as warfarin" is a question
    a patient can answer, and often better than their record can.
    """

    PATIENT = "patient"
    CLINICIAN = "clinician"

    @property
    def can_measure(self) -> bool:
        """May this audience be asked for an observation?"""
        return self is Audience.CLINICIAN


class StopReason(StrEnum):
    """Why an interview ended. Each is a different thing to show the person."""

    #: A rule fired at emergency level. Stop asking and say what to do.
    EMERGENCY = "emergency"
    #: Nothing left to ask that could still change the answer. The only ending that is complete.
    NOTHING_LEFT_TO_ASK = "nothing_left_to_ask"
    #: The cap was reached. The history is explicitly incomplete.
    QUESTION_LIMIT = "question_limit"


@dataclass(frozen=True, slots=True)
class Reply:
    """One answer given during the interview.

    `value` carries a measurement for an `observation:` key; `answer` carries yes/no/unsure for a
    `symptom:` or `fact:` key. Exactly one of them is meaningful, which the constructor enforces
    rather than trusting the caller.
    """

    key: str
    answer: Answer | None = None
    value: float | None = None

    def __post_init__(self) -> None:
        kind, _, name = self.key.partition(":")
        if kind not in {"symptom", "fact", "observation"} or not name:
            raise ValueError(f"{self.key!r} is not a vocabulary key")
        if kind == "observation":
            if self.value is None and self.answer is not Answer.UNSURE:
                raise ValueError(f"{self.key} needs a measurement, or unsure")
        elif self.answer is None:
            raise ValueError(f"{self.key} needs an answer")


@dataclass(frozen=True, slots=True)
class Extraction:
    """What a model read out of the opening complaint, after the vocabulary check."""

    present: tuple[str, ...] = ()
    denied: tuple[str, ...] = ()
    #: Names the model returned that are not in the rule set's vocabulary. Dropped, never guessed
    #: at, and reported so that a vocabulary gap shows up as a gap rather than as silence.
    unrecognised: tuple[str, ...] = ()
    #: Names it put in both lists. Dropped from both: a contradiction is not information.
    contradictory: tuple[str, ...] = ()
    backend: str = ""
    model: str = ""

    @property
    def is_real(self) -> bool:
        return bool(self.backend) and self.backend != "stub"


@dataclass(frozen=True, slots=True)
class Transcript:
    """Everything said so far. This is the whole interview: there is no state on the server."""

    complaint: str = ""
    age_years: int | None = None
    extraction: Extraction = field(default_factory=Extraction)
    replies: tuple[Reply, ...] = ()

    @property
    def asked(self) -> frozenset[str]:
        """Keys already put to the person, whatever they answered. Never asked twice."""
        return frozenset(reply.key for reply in self.replies)

    @property
    def questions_asked(self) -> int:
        return len(self.replies)

    def presentation(self, *, history_is_complete: bool = False) -> Presentation:
        """What is known, in the rules' own terms.

        An `unsure` answer deliberately reaches neither `symptoms` nor `denied`, so the rule that
        was waiting on it stays unknown. That is the correct state and the reportable one; folding
        unsure into "no" would silence a rule on the strength of somebody not knowing.
        """
        symptoms = set(self.extraction.present)
        denied = set(self.extraction.denied)
        facts: dict[str, bool] = {}
        observations: dict[str, float] = {}
        if self.age_years is not None:
            # Age is an observation to the rules — several are written for infants or for the
            # over-fifties — and one a person can answer without equipment. Not passing it here
            # would leave those rules undecided with the answer already in front of them.
            observations["age_years"] = float(self.age_years)
            if self.age_years >= 1:
                # Whole years say nothing precise about an infant: "0" could be three days or
                # eleven months, and the rules for the very young turn on exactly that difference.
                # So age in months is derived only where it cannot mislead, and asked otherwise.
                observations["age_months"] = float(self.age_years * 12)
        for reply in self.replies:
            kind, _, name = reply.key.partition(":")
            if kind == "observation":
                if reply.value is not None:
                    observations[name] = reply.value
            elif reply.answer is Answer.UNSURE:
                # Whatever was read out of the complaint, the person has now said they do not
                # know. Their answer wins, and the rule goes back to unknown.
                symptoms.discard(name)
                denied.discard(name)
            elif kind == "symptom":
                yes = reply.answer is Answer.YES
                (symptoms if yes else denied).add(name)
                (denied if yes else symptoms).discard(name)
            elif kind == "fact":
                facts[name] = reply.answer is Answer.YES
        return Presentation(
            symptoms=frozenset(symptoms),
            denied=frozenset(denied),
            observations=observations,
            facts=facts,
            history_is_complete=history_is_complete,
        )


@dataclass(frozen=True, slots=True)
class InterviewTurn:
    """The state of an interview after one step, and what to put next."""

    transcript: Transcript
    assessment: RedFlagAssessment
    #: The next question, or None when the interview is over.
    question: Question | None
    #: Questions this audience cannot be asked, so a clinician can see what is still open. For a
    #: patient these are the measurements: unknown, reportable, and nobody's fault.
    cannot_ask: tuple[Question, ...] = ()
    #: One sentence of acknowledgement to show above the question. Never a question itself.
    preamble: str = ""
    stop_reason: StopReason | None = None
    #: True when the history was taken to exhaustion, so an unasked symptom counts as absent.
    history_is_complete: bool = False
    #: Set when a model wrote the preamble; empty when none did.
    preamble_backend: str = ""

    @property
    def finished(self) -> bool:
        return self.question is None

    @property
    def level(self) -> UrgencyLevel | None:
        return self.assessment.level


def next_turn(
    transcript: Transcript,
    *,
    audience: Audience = Audience.PATIENT,
    ruleset: Ruleset | None = None,
    gateway: Gateway | None = None,
    limit: int = MAX_QUESTIONS,
) -> InterviewTurn:
    """Assess what is known, then choose the next question. A pure function of the transcript.

    `gateway` is used only to write the preamble, and only when there is a question to introduce.
    Without one the question still goes out, in its own reviewed words.
    """
    rules = ruleset or get_ruleset()
    assessment = assess(transcript.presentation(), rules)

    # Emergency first, before anything is worked out about completeness. When a rule fires, the
    # engine stops proposing questions — there is no level above emergency left to chase — so
    # "no questions left" is true of every emergency and says nothing about the history. Claiming
    # a complete history from it would turn four answered questions into a systematic history and
    # every unasked symptom into an absent one, on the strength of an artefact.
    if assessment.level is UrgencyLevel.EMERGENCY:
        return InterviewTurn(
            transcript=transcript,
            assessment=assessment,
            question=None,
            stop_reason=StopReason.EMERGENCY,
            history_is_complete=False,
        )

    open_questions = [question for question in assessment.questions if question.key not in transcript.asked]
    remaining = [question for question in open_questions if _can_ask(question, audience, rules)]
    cannot_ask = tuple(question for question in open_questions if not _can_ask(question, audience, rules))

    if not remaining:
        # Everything askable has been asked, so the symptom history is complete — and that changes
        # what the rules can decide, because an unasked symptom now counts as absent rather than
        # unknown. Re-run them with the claim in place; it can itself fire a rule, by settling a
        # "no such symptom" branch that was previously undecided.
        final = assess(transcript.presentation(history_is_complete=True), rules)
        return InterviewTurn(
            transcript=transcript,
            assessment=final,
            question=None,
            cannot_ask=cannot_ask,
            stop_reason=(
                StopReason.EMERGENCY if final.level is UrgencyLevel.EMERGENCY else StopReason.NOTHING_LEFT_TO_ASK
            ),
            history_is_complete=True,
        )

    if transcript.questions_asked >= limit:
        return InterviewTurn(
            transcript=transcript,
            assessment=assessment,
            question=None,
            cannot_ask=cannot_ask,
            stop_reason=StopReason.QUESTION_LIMIT,
            history_is_complete=False,
        )

    question = remaining[0]
    preamble, backend = _preamble(gateway, transcript, question) if gateway else ("", "")
    return InterviewTurn(
        transcript=transcript,
        assessment=assessment,
        question=question,
        cannot_ask=cannot_ask,
        preamble=preamble,
        preamble_backend=backend,
    )


def _can_ask(question: Question, audience: Audience, ruleset: Ruleset) -> bool:
    """Can this audience answer this question at all?

    Which observations a person can report is a property of the observation, so it is declared
    beside it in the rule file rather than listed here: an age or a duration is self-reported, a
    blood pressure is not. An observation added there without that decision is not asked of a
    patient, which is the safe way round.
    """
    kind, _, name = question.key.partition(":")
    if audience.can_measure or kind != "observation":
        return True
    observation = ruleset.observations.get(name)
    return observation is not None and observation.self_reported


# --- Reading the opening complaint -------------------------------------------------------------


class ComplaintSymptoms(BaseModel):
    """What a model may return when reading a complaint. Names only — it invents nothing else."""

    present: list[str] = Field(default_factory=list, description="Vocabulary names the person described")
    denied: list[str] = Field(default_factory=list, description="Vocabulary names the person ruled out")


EXTRACTION_SYSTEM = """You read what a person says about their health and name it in a fixed \
vocabulary. You do not diagnose, advise, or decide anything.

Rules you must follow:
- Use only names from the vocabulary given to you. Never invent a name, and never return a name \
that is not in the list, even if the person clearly described something.
- Put a name in "present" only if the person said it is happening. Put it in "denied" only if they \
said it is not. If they did not mention it, leave it out of both — somebody not mentioning chest \
pain has not denied chest pain.
- Do not infer. "I feel awful" is not a fever. A cough is not breathlessness.
- Return nothing at all rather than a guess."""


def extract_complaint(
    gateway: Gateway,
    complaint: str,
    *,
    vocabulary: Vocabulary | None = None,
    age_years: int | None = None,
) -> Extraction:
    """Read a free-text complaint into the symptom vocabulary, dropping anything invented.

    The vocabulary is both halves at once — what the rules can reason about and what the
    classifier can read — because a complaint is written without regard for which of the two it
    lands in, and reading it into one of them throws the other away.

    Never raises: a complaint that cannot be read becomes an empty extraction, and the interview
    then starts from its first question instead of from what the person already told it. Worse,
    and still working, is the right failure here.
    """
    terms = vocabulary or get_vocabulary()
    text = complaint.strip()[:MAX_COMPLAINT_CHARACTERS]
    if not text:
        return Extraction()

    try:
        reply = gateway.ask(
            Task.SYMPTOM_EXTRACTION,
            (
                Message("system", EXTRACTION_SYSTEM),
                Message("user", _extraction_prompt(text, terms, age_years)),
            ),
            ComplaintSymptoms,
        )
    except LlmError as error:
        logger.warning("complaint_not_read", extra={"code": error.code}, exc_info=True)
        return Extraction()

    # A name in both lists is a contradiction, and the safe reading of a contradiction is that the
    # person said neither. The question for it is then asked, which is the right outcome.
    return given_extraction(
        reply.value.present,
        reply.value.denied,
        vocabulary=terms,
        backend=reply.completion.backend,
        model=reply.completion.model,
    )


def given_extraction(
    present: Sequence[str],
    denied: Sequence[str],
    *,
    vocabulary: Vocabulary | None = None,
    backend: str = "",
    model: str = "",
) -> Extraction:
    """Check symptom names that did not come from a model here and now.

    A client handing back an earlier turn's extraction, so the complaint is read once rather than
    once per question, is handing back names the server must check again: the vocabulary is the
    boundary, and something that crosses it has to be checked at the boundary whoever sent it.
    `backend` and `model` are recorded only when the caller can vouch for them, which a client
    cannot — the API leaves them empty, and a replayed transcript in a test may set them.
    """
    terms = vocabulary or get_vocabulary()
    known, unrecognised = terms.known(present)
    ruled_out, more = terms.known(denied)
    contradictory = known & ruled_out
    return Extraction(
        present=tuple(sorted(known - contradictory)),
        denied=tuple(sorted(ruled_out - contradictory)),
        unrecognised=tuple(sorted(unrecognised | more)),
        contradictory=tuple(sorted(contradictory)),
        backend=backend,
        model=model,
    )


def _extraction_prompt(complaint: str, vocabulary: Vocabulary, age_years: int | None) -> str:
    """The vocabulary, then what the person said. The marker format is the offline reader's too."""
    lines = [f"TERM {name} — {term.label}" for name, term in vocabulary.terms.items()]
    age = f"\nAGE: {age_years}" if age_years is not None else ""
    return "VOCABULARY\n" + "\n".join(lines) + f"\nEND VOCABULARY{age}\n\nWHAT THE PERSON SAID: {complaint}"


# --- The sentence before the question -----------------------------------------------------------


class Preamble(BaseModel):
    """One sentence of acknowledgement. Not a question, and not advice."""

    sentence: str = Field(default="", max_length=240)


PREAMBLE_SYSTEM = """You write one short sentence to put before a question a patient is about to be \
asked, so the questions do not feel like a form.

Rules you must follow:
- One sentence. Twenty words at most.
- Acknowledge what they have already said. Do not repeat the question, do not ask anything, and do \
not use a question mark.
- Give no advice, no reassurance about what it might be, and no opinion on how serious it is. You \
do not know, and saying otherwise could stop someone seeking help.
- If there is nothing worth saying, return an empty sentence. That is a good answer."""


def _preamble(gateway: Gateway, transcript: Transcript, question: Question) -> tuple[str, str]:
    """A sentence to soften the next question, or nothing. Never a question, never advice."""
    if not transcript.complaint.strip():
        return "", ""
    try:
        reply = gateway.ask(
            Task.INTERVIEW_QUESTION,
            (
                Message("system", PREAMBLE_SYSTEM),
                Message(
                    "user",
                    f"WHAT THEY SAID: {transcript.complaint.strip()[:MAX_COMPLAINT_CHARACTERS]}\n"
                    f"QUESTION ABOUT TO BE ASKED: {question.text}",
                ),
            ),
            Preamble,
            max_tokens=120,
        )
    except LlmError as error:
        logger.warning("preamble_not_written", extra={"code": error.code}, exc_info=True)
        return "", ""

    sentence = " ".join(reply.value.sentence.split())
    # The one hard rule: it may not ask anything. A model that slips a second question in here
    # would be asking something no rule is waiting for and nobody reviewed.
    if "?" in sentence:
        logger.warning("preamble_asked_a_question", extra={"sentence": sentence})
        return "", reply.completion.backend
    return sentence, reply.completion.backend


# --- With no model installed ----------------------------------------------------------------------

_TERM_LINE = re.compile(r"^TERM (?P<name>\S+) — (?P<label>.+)$", re.MULTILINE)
_SAID = re.compile(r"^WHAT THE PERSON SAID: (?P<text>.*)$", re.MULTILINE | re.DOTALL)
_WORD = re.compile(r"[a-z]+")

#: Words too common to identify a symptom on their own. A complaint mentioning "pain" must not
#: match every term with "pain" in its label, or the interview would start from a dozen symptoms
#: the person never described.
_WEAK = frozenset(
    """a an and are as at be but by feel feeling for from has have in is it my not of on or pain
    the to with""".split()
)


@responder(Task.SYMPTOM_EXTRACTION)
def _offline_extraction(request: Generation) -> str:
    """Read a complaint without a model: a term whose distinctive label words are all present.

    Deliberately strict. It matches "chest pain" from "crushing chest pain", and matches nothing
    from "I feel awful" — which is correct, because "I feel awful" names no symptom. A loose
    matcher would seed the interview with symptoms the person never mentioned, and every rule
    resting on them would then fire or be ruled out on the strength of a guess.

    It never denies anything: working out that somebody ruled a symptom *out* needs the negation
    read properly, and a word-matcher reading "no chest pain" would record chest pain.
    """
    body = "\n\n".join(message.content for message in request.messages)
    said = _SAID.search(body)
    spoken = set(_WORD.findall(said.group("text").lower())) if said else set()
    present = [
        name
        for name, label in ((m.group("name"), m.group("label")) for m in _TERM_LINE.finditer(body))
        if (distinctive := set(_WORD.findall(label.lower())) - _WEAK) and distinctive <= spoken
    ]
    return json.dumps({"present": sorted(present), "denied": []})


@responder(Task.INTERVIEW_QUESTION)
def _offline_preamble(_: Generation) -> str:
    """No sentence at all. The question is already written for the person and stands alone."""
    return json.dumps({"sentence": ""})


def offline_notice() -> str:
    """What to show when no model read the complaint."""
    return (
        "No language model is installed, so what you typed was matched word by word rather than "
        f"read. The questions below are unaffected. {STUB_NOTICE}"
    )


def vocabulary(ruleset: Ruleset | None = None) -> Mapping[str, str]:
    """The symptom names the interview can record, with their labels. For the API and the tests."""
    terms = get_vocabulary() if ruleset is None else vocabulary_of(ruleset, symptom_columns())
    return terms.labels()

"""The adaptive symptom interview's contract, which is the whole interview.

There is no interview resource on the server: every request carries the transcript, and the reply
carries back everything the next request needs. That is not an optimisation. An interview that
lives only in its transcript can be replayed exactly — in a test, in an experiment, or by a
clinician asking why a question was asked — and a half-finished one cannot be left in a table with
somebody's symptoms in it, waiting to expire.
"""

from pydantic import BaseModel, Field, model_validator

from app.models.assessment import UrgencyLevel
from app.schemas.clinical import RedFlagsRead
from app.services.interview import MAX_COMPLAINT_CHARACTERS, MAX_QUESTIONS, Answer, Audience


class ReplyIn(BaseModel):
    """One answer already given. `value` for a measurement, `answer` for a yes/no question."""

    key: str = Field(max_length=120, description="The vocabulary key that was asked")
    answer: Answer | None = None
    value: float | None = Field(None, description="The measurement, for an observation: key")

    @model_validator(mode="after")
    def one_kind_of_answer(self) -> "ReplyIn":
        kind, _, name = self.key.partition(":")
        if kind not in {"symptom", "fact", "observation"} or not name:
            raise ValueError(f"{self.key!r} is not a vocabulary key")
        if kind == "observation":
            if self.value is None and self.answer is not Answer.UNSURE:
                raise ValueError(f"{self.key} needs a measurement, or an answer of unsure")
        elif self.answer is None:
            raise ValueError(f"{self.key} needs an answer of yes, no or unsure")
        return self


class ExtractionIn(BaseModel):
    """What an earlier turn read out of the complaint, handed back so it is read only once.

    Only the two lists come back, never the backend or the model that produced them: a client
    saying "a real model read this" about something no model touched would put a claim on screen
    that the server cannot check. Both lists are re-checked against the rule set's vocabulary on
    arrival, exactly as a model's answer is, so a name the rules do not know is dropped here too.
    """

    present: list[str] = Field(default_factory=list, max_length=80)
    denied: list[str] = Field(default_factory=list, max_length=80)


class ExtractionRead(BaseModel):
    """What the opening complaint was read as, including what was thrown away and why."""

    present: list[str]
    denied: list[str]
    #: Names that are not in the rule set's vocabulary. Dropped, and shown so that a gap in the
    #: vocabulary looks like a gap rather than like the person never having said anything.
    unrecognised: list[str]
    #: Names given as both present and denied. Dropped from both; the question is then asked.
    contradictory: list[str]
    backend: str
    model: str


class InterviewQuestion(BaseModel):
    """Something to ask, in the words the rule was reviewed with."""

    key: str
    text: str
    level: UrgencyLevel
    #: The rules waiting on this answer, so a clinician can see why it is being asked.
    rule_ids: list[str]
    #: symptom, fact or observation. An observation is measured, not answered.
    kind: str


class InterviewRequest(BaseModel):
    """A whole interview so far. Send it with no replies to start one."""

    complaint: str = Field("", max_length=MAX_COMPLAINT_CHARACTERS, description="What the person said, in their words")
    age_years: int | None = Field(None, ge=0, le=130)
    audience: Audience = Audience.PATIENT
    #: Omit on the first turn so the complaint is read; send back what the reply returned on every
    #: turn after it. Omitting it later is not an error — it costs another reading of the complaint.
    extraction: ExtractionIn | None = None
    replies: list[ReplyIn] = Field(default_factory=list, max_length=MAX_QUESTIONS * 2)

    @model_validator(mode="after")
    def each_question_answered_once(self) -> "InterviewRequest":
        keys = [reply.key for reply in self.replies]
        if len(keys) != len(set(keys)):
            raise ValueError("A question cannot be answered twice in one transcript")
        return self


class InterviewTurnRead(BaseModel):
    """One step of an interview: what to ask next, and what the rules make of it so far.

    `red_flags` is the same read model the visit workspace shows, deliberately: the interview is
    not a second opinion running beside the rules, it is the same rules being fed answers.
    """

    #: The next question, or null when the interview is over.
    question: InterviewQuestion | None
    #: One sentence of acknowledgement to show above the question. Never contains a question.
    preamble: str = ""
    finished: bool
    #: emergency, nothing_left_to_ask or question_limit. Null while the interview is still running.
    stop_reason: str | None
    #: True only when every askable question was asked, which is what lets an unasked symptom count
    #: as absent. False on every interview cut short, including every emergency.
    history_is_complete: bool
    red_flags: RedFlagsRead
    extraction: ExtractionRead
    #: Open questions this audience cannot answer — for a patient, the measurements. Reported so a
    #: clinician can see what is still unknown, and that nobody was asked to guess at it.
    cannot_ask: list[InterviewQuestion]
    questions_asked: int
    questions_remaining: int
    #: Shown when no model read the complaint, or when one wrote the sentence above the question.
    notice: str = ""


class VocabularyRead(BaseModel):
    """Every symptom the interview can record, with the words it uses for each."""

    ruleset_version: str
    symptoms: dict[str, str]

"""What one triage returns: the decision, what decided it, and the words for it.

The decision and the explanation are separate objects in this contract on purpose. A client that
shows only the explanation is showing a rendering; the level, the rules that fired and the
differential are the result, and they are there whether or not a model ever wrote a sentence.
"""

from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.models.assessment import UrgencyLevel
from app.schemas.clinical import RedFlagsRead
from app.schemas.interview import ExtractionRead, InterviewRequest
from app.schemas.knowledge import PassageRead


class TriageRequest(InterviewRequest):
    """An interview transcript, and an acknowledgement that this is not a diagnosis."""

    session_identifier: str | None = Field(None, max_length=120)
    source: str = Field("web", max_length=40)
    disclaimer_acknowledged: bool = False
    #: Normally worked out by replaying the interview. A caller that took the history elsewhere and
    #: knows it is complete may say so; it is never inferred from a transcript simply running out.
    history_is_complete: bool | None = None

    @model_validator(mode="after")
    def disclaimer_is_required(self) -> "TriageRequest":
        if not self.disclaimer_acknowledged:
            raise ValueError("Medical disclaimer acknowledgment is required")
        return self


class CandidateRead(BaseModel):
    """One possibility from the symptom model, with how soon the clinic treats it."""

    label: str
    probability: float
    rank: int
    #: The urgency mapped to this condition, or null where the map has no entry — in which case it
    #: cannot have raised the level, which is why the null is reported rather than hidden.
    urgency: UrgencyLevel | None


class ExplanationRead(BaseModel):
    """The decision in plain words, and everything needed to judge those words."""

    text: str
    #: False when the text is the reviewed wording from the rules rather than a model's sentence.
    written_by_model: bool
    #: Why a model's explanation was not used: disagreed_with_the_decision, reassured,
    #: named_a_dose, unsupported, model_failed or no_evidence. Null when one was.
    withheld: str | None
    citations: list[PassageRead]
    unsupported_numbers: list[str]
    support: float
    needs_review: bool
    warnings: list[str]
    corpus_version: str
    backend: str
    model: str
    duration_ms: float


class TriageRead(BaseModel):
    """One triage decision. The level here is the answer; everything else explains it."""

    #: Set when the decision was recorded, which is every call that reaches this contract.
    assessment_id: UUID | None
    level: UrgencyLevel
    #: Which stage set the level: red_flag, model, abstention, safety_net or default.
    decided_by: str
    summary: str
    explanation: ExplanationRead
    #: What the rules made of the answers, in the same shape the visit workspace shows.
    red_flags: RedFlagsRead | None
    differential: list[CandidateRead]
    #: True when the model named nothing it was confident enough to include. The level is then
    #: "needs to be seen in the next few days", never routine: not knowing is not reassurance.
    abstained: bool
    safety_netted: bool
    extraction: ExtractionRead
    #: Symptoms the rules know and the classifier has no column for, so it never saw them.
    unmapped_symptoms: list[str]
    #: Questions that could still change this answer and have not been asked.
    unanswered: list[str]
    #: False whenever the history is incomplete, which is every interview cut short.
    history_is_complete: bool
    ruleset_version: str
    notice: str

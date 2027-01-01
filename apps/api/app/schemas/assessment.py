"""Assessment API contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, model_validator

from app.schemas.catalog import ConditionDetail


class AssessmentCreate(BaseModel):
    session_identifier: str | None = None
    source: str = "web"
    disclaimer_acknowledged: bool = False


class AssessmentShell(BaseModel):
    assessment_id: UUID
    status: str
    started_at: datetime


class PredictionRequest(AssessmentCreate):
    symptoms: list[str] | None = None
    symptom_text: str | None = None

    @model_validator(mode="after")
    def input_present(self):
        if not self.symptoms and not (self.symptom_text or "").strip():
            raise ValueError("Provide symptoms or symptom_text")
        if self.symptoms and self.symptom_text:
            raise ValueError("Provide symptoms or symptom_text, not both")
        if not self.disclaimer_acknowledged:
            raise ValueError("Medical disclaimer acknowledgment is required")
        return self


class DifferentialItem(BaseModel):
    """One condition in the differential, with what argued for it and where it is known from."""

    condition: str
    probability: float
    rank: int
    icd10: str | None = None
    sources: list[str] = []
    supported_by: list[str] = []


class FollowUpQuestion(BaseModel):
    """Something worth asking, when the findings so far do not narrow anything down."""

    id: str
    question: str


class PredictionResponse(BaseModel):
    assessment_id: UUID
    request_id: str
    result_status: str
    predicted_condition: str | None
    raw_model_label: str | None
    canonical_condition: str | None
    canonical_condition_id: UUID | None
    resolved_alias: str | None
    recognized_symptoms: list[str]
    unknown_symptoms: list[str]
    duplicate_symptoms: list[str]
    suggestions: dict[str, str]
    safety_messages: list[str]
    model: dict[str, str]
    dataset: dict[str, str]
    input_feature_count: int
    condition_details: ConditionDetail | None
    generated_at: datetime
    #: The ranked differential from the combined condition knowledge base. Empty when the findings
    #: given do not support a ranking — which is a result, not a failure.
    differential: list[DifferentialItem] = []
    #: False when one or two findings are consistent with too much to narrow down. The previous
    #: model had no way to say this and answered AIDS for a fever.
    enough_information: bool = True
    #: What to ask next when there is not enough: the findings that would separate the leaders
    #: fastest, so a refusal is a next step rather than a dead end.
    ask_about: list[FollowUpQuestion] = []
    #: Why there is not enough, in words meant for the person who asked.
    ranking_notice: str = ""


class AssessmentRead(BaseModel):
    assessment_id: UUID
    status: str
    started_at: datetime
    completed_at: datetime | None
    session_identifier: str | None
    result: PredictionResponse | None

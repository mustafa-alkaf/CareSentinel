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


class AssessmentRead(BaseModel):
    assessment_id: UUID
    status: str
    started_at: datetime
    completed_at: datetime | None
    session_identifier: str | None
    result: PredictionResponse | None

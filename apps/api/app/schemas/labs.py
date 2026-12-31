"""Request and response bodies for the laboratory catalogue, orders and results."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.models.labs import LabOrderStatus, LabPriority, ResultFlag


class AnalyteRead(BaseModel):
    code: str
    name: str
    unit: str
    decimals: int
    reference: str
    note: str | None


class PanelRead(BaseModel):
    code: str
    name: str
    specimen: str
    analytes: list[AnalyteRead]


class LabOrderCreate(BaseModel):
    panel_code: str = Field(min_length=1, max_length=80)
    priority: LabPriority = LabPriority.ROUTINE
    clinical_details: str | None = Field(default=None, max_length=500)


class LabOrderCancel(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class LabResultEntry(BaseModel):
    analyte_code: str = Field(min_length=1, max_length=80)
    value: float | None = None
    text_value: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def needs_a_value(self) -> "LabResultEntry":
        if self.value is None and not (self.text_value or "").strip():
            raise ValueError("Give a numeric value or a comment for each analyte")
        return self


class LabResultsCreate(BaseModel):
    results: list[LabResultEntry] = Field(min_length=1, max_length=40)


class LabReview(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


class LabResultRead(BaseModel):
    id: UUID
    analyte_code: str
    analyte_name: str
    value: float | None
    text_value: str | None
    unit: str
    decimals: int
    flag: ResultFlag
    reference_text: str | None
    note: str | None
    recorded_at: datetime
    recorded_by: str | None


class LabOrderRead(BaseModel):
    id: UUID
    encounter_id: UUID
    patient_id: UUID
    panel_code: str
    panel_name: str
    specimen: str
    priority: LabPriority
    status: LabOrderStatus
    clinical_details: str | None
    ordered_at: datetime
    ordered_by: str
    collected_at: datetime | None
    resulted_at: datetime | None
    cancel_reason: str | None
    reviewed_at: datetime | None
    reviewed_by: str | None
    review_comment: str | None
    has_critical_result: bool
    results: list[LabResultRead]


class LabWorklistEntry(BaseModel):
    """A resulted test waiting for a doctor to review, for the clinic's worklist."""

    order: LabOrderRead
    patient_name: str
    medical_record_number: str

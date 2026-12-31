"""Request and response bodies for the formulary and prescriptions."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.medication import AlertKind, AlertSeverity


class ProductRead(BaseModel):
    strength: str
    form: str
    route: str


class DrugRead(BaseModel):
    code: str
    name: str
    synonyms: list[str]
    classes: list[str]  # class names, for display
    products: list[ProductRead]
    caution: str | None


class PrescriptionDraft(BaseModel):
    """What the safety checks need: the product and when it starts."""

    drug_code: str = Field(min_length=1, max_length=80)
    strength: str = Field(min_length=1, max_length=80)
    form: str = Field(min_length=1, max_length=80)
    start_on: date | None = None


class PrescriptionCreate(PrescriptionDraft):
    dose: str = Field(min_length=1, max_length=80, description="How much per dose, e.g. '1 capsule'")
    frequency: str = Field(min_length=1, max_length=80, description="e.g. 'three times a day'")
    duration_days: int | None = Field(default=None, ge=1, le=365, description="Empty for a long-term medicine")
    quantity: str | None = Field(default=None, max_length=80)
    instructions: str | None = Field(default=None, max_length=500)
    override_reason: str | None = Field(default=None, max_length=1000)


class PrescriptionUpdate(BaseModel):
    status: Literal["stopped", "entered_in_error"]
    reason: str = Field(min_length=5, max_length=500)


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: AlertKind
    severity: AlertSeverity
    rule: str
    message: str
    advice: str | None
    related_prescription_id: UUID | None = None
    related_allergy_id: UUID | None = None
    overridden: bool = False


class PrescriptionCheck(BaseModel):
    formulary_version: str
    blocked: bool
    override_required: bool
    alerts: list[AlertRead]


PrescriptionDisplayStatus = Literal["active", "completed", "stopped", "entered_in_error"]


class PrescriptionRead(BaseModel):
    id: UUID
    encounter_id: UUID
    drug_code: str
    drug_name: str
    strength: str
    form: str
    route: str
    dose: str
    frequency: str
    duration_days: int | None
    quantity: str | None
    instructions: str | None
    start_on: date
    end_on: date | None
    status: PrescriptionDisplayStatus
    prescriber_name: str
    issued_at: datetime
    override_reason: str | None
    stop_reason: str | None
    stopped_at: datetime | None
    alerts: list[AlertRead]

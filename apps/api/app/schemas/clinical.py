"""Request and response bodies for the clinical record."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.assessment import UrgencyLevel
from app.models.clinical import (
    AllergyCategory,
    AllergySeverity,
    AllergyStatus,
    ClinicalStatus,
    Consciousness,
    DiagnosisRank,
    EncounterStatus,
    News2Risk,
    NoteKind,
    NoteStatus,
)
from app.schemas.knowledge import RetrievedRead
from app.schemas.labs import LabOrderRead
from app.schemas.medication import PrescriptionRead

Text = Field(default=None, max_length=10_000)


class Icd10Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    billable: bool
    short_description: str
    long_description: str


# --- Vital signs ----------------------------------------------------------------------


class VitalSignsCreate(BaseModel):
    appointment_id: UUID | None = None
    encounter_id: UUID | None = None
    respiratory_rate: int | None = Field(default=None, ge=1, le=80, description="Breaths per minute")
    spo2: int | None = Field(default=None, ge=40, le=100, description="Oxygen saturation, %")
    on_supplemental_oxygen: bool | None = None
    temperature_c: float | None = Field(default=None, ge=25, le=45)
    systolic_bp: int | None = Field(default=None, ge=40, le=300, description="mmHg")
    diastolic_bp: int | None = Field(default=None, ge=20, le=200, description="mmHg")
    heart_rate: int | None = Field(default=None, ge=20, le=300, description="Beats per minute")
    consciousness: Consciousness | None = None
    weight_kg: float | None = Field(default=None, gt=0, le=500)
    height_cm: float | None = Field(default=None, gt=20, le=260)
    pain_score: int | None = Field(default=None, ge=0, le=10)

    @model_validator(mode="after")
    def check(self) -> "VitalSignsCreate":
        measured = self.model_dump(exclude={"appointment_id", "encounter_id"}, exclude_none=True)
        if not measured:
            raise ValueError("Record at least one observation")
        if (self.systolic_bp is None) != (self.diastolic_bp is None):
            raise ValueError("Record both systolic and diastolic blood pressure")
        if self.systolic_bp is not None and self.diastolic_bp is not None and self.diastolic_bp >= self.systolic_bp:
            raise ValueError("Diastolic pressure must be lower than systolic pressure")
        return self


class VitalSignsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    patient_id: UUID
    appointment_id: UUID | None
    encounter_id: UUID | None
    recorded_at: datetime
    recorded_by: str | None = None
    respiratory_rate: int | None
    spo2: int | None
    on_supplemental_oxygen: bool | None
    temperature_c: float | None
    systolic_bp: int | None
    diastolic_bp: int | None
    heart_rate: int | None
    consciousness: Consciousness | None
    weight_kg: float | None
    height_cm: float | None
    bmi: float | None = None
    pain_score: int | None
    news2_score: int | None
    news2_risk: News2Risk | None
    news2_note: str | None


# --- Notes ----------------------------------------------------------------------------


class NoteWrite(BaseModel):
    subjective: str | None = Text
    objective: str | None = Text
    assessment: str | None = Text
    plan: str | None = Text


class AddendumCreate(BaseModel):
    body: str = Field(min_length=3, max_length=10_000)


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    encounter_id: UUID
    author_user_id: UUID
    author_name: str
    kind: NoteKind
    status: NoteStatus
    amends_note_id: UUID | None
    subjective: str | None
    objective: str | None
    assessment: str | None
    plan: str | None
    body: str | None
    signed_at: datetime | None
    created_at: datetime
    updated_at: datetime


# --- Diagnoses ------------------------------------------------------------------------


class DiagnosisCreate(BaseModel):
    code: str = Field(min_length=3, max_length=10)
    rank: DiagnosisRank = DiagnosisRank.SECONDARY
    is_chronic: bool = False
    onset_on: date | None = None
    comment: str | None = Field(default=None, max_length=500)


class DiagnosisUpdate(BaseModel):
    clinical_status: ClinicalStatus | None = None
    rank: DiagnosisRank | None = None
    is_chronic: bool | None = None
    resolved_on: date | None = None
    comment: str | None = Field(default=None, max_length=500)


class DiagnosisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    patient_id: UUID
    encounter_id: UUID
    code: str
    description: str
    rank: DiagnosisRank
    clinical_status: ClinicalStatus
    is_chronic: bool
    onset_on: date | None
    resolved_on: date | None
    comment: str | None
    recorded_at: datetime


# --- Allergies ------------------------------------------------------------------------


class AllergyCreate(BaseModel):
    substance: str = Field(min_length=2, max_length=160)
    category: AllergyCategory
    drug_code: str | None = Field(default=None, max_length=80)
    drug_class: str | None = Field(default=None, max_length=80)
    reaction: str | None = Field(default=None, max_length=300)
    severity: AllergySeverity | None = None


class AllergyUpdate(BaseModel):
    status: AllergyStatus | None = None
    reaction: str | None = Field(default=None, max_length=300)
    severity: AllergySeverity | None = None


class AllergyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    substance: str
    category: AllergyCategory
    drug_code: str | None
    drug_class: str | None
    reaction: str | None
    severity: AllergySeverity | None
    status: AllergyStatus
    created_at: datetime


class AllergyList(BaseModel):
    reviewed_at: datetime | None
    allergies: list[AllergyRead]


# --- Encounters -----------------------------------------------------------------------


class EncounterPatient(BaseModel):
    id: UUID
    name: str
    medical_record_number: str
    date_of_birth: date | None
    sex_at_birth: str | None


class RedFlagRuleRead(BaseModel):
    id: str
    title: str
    level: UrgencyLevel
    category: str
    advice: str
    rationale: str
    source: str


class RedFlagQuestionRead(BaseModel):
    """Something still to ask or measure, and the most urgent rule waiting on the answer."""

    key: str
    text: str
    level: UrgencyLevel


class RedFlagsRead(BaseModel):
    """What the red-flag rules make of the observations recorded in this visit.

    `unanswered` holds only the rules already part-way matched: with little recorded, almost every
    rule is undecided, and listing them all would say nothing. `questions` is capped for the same
    reason, most urgent first.
    """

    ruleset_version: str
    level: UrgencyLevel | None
    summary: str
    fired: list[RedFlagRuleRead]
    unanswered: list[RedFlagRuleRead]
    questions: list[RedFlagQuestionRead]
    notice: str


class EncounterRead(BaseModel):
    id: UUID
    status: EncounterStatus
    appointment_id: UUID | None
    patient: EncounterPatient
    practitioner_id: UUID
    practitioner_name: str
    started_at: datetime
    finished_at: datetime | None
    chief_complaint: str | None
    vitals: list[VitalSignsRead]
    notes: list[NoteRead]
    diagnoses: list[DiagnosisRead]
    prescriptions: list[PrescriptionRead]  # written in this visit, whatever their status now
    medications: list[PrescriptionRead]  # the patient's current prescriptions, from any visit
    lab_orders: list[LabOrderRead]  # requested in this visit
    allergies: AllergyList
    # Computed from the latest recorded observations; None until any are recorded.
    red_flags: RedFlagsRead | None


class EncounterSummary(BaseModel):
    id: UUID
    status: EncounterStatus
    practitioner_name: str
    started_at: datetime
    finished_at: datetime | None
    chief_complaint: str | None
    primary_diagnosis: str | None


class ChiefComplaintUpdate(BaseModel):
    chief_complaint: str | None = Field(default=None, max_length=1000)


# --- Patient-level views --------------------------------------------------------------


class AccessRead(BaseModel):
    basis: Literal["treating", "emergency"] | None
    can_request_emergency: bool
    emergency_expires_at: datetime | None


class EmergencyAccessCreate(BaseModel):
    reason: str = Field(min_length=15, max_length=1000, description="Why the record is needed now")


class EmergencyAccessRead(BaseModel):
    id: UUID
    user_id: UUID
    user_name: str
    patient_id: UUID
    patient_name: str
    medical_record_number: str
    reason: str
    granted_at: datetime
    expires_at: datetime


class ClinicalSummary(BaseModel):
    allergies: AllergyList
    problems: list[DiagnosisRead]
    medications: list[PrescriptionRead]  # current prescriptions
    lab_orders: list[LabOrderRead]
    latest_vitals: VitalSignsRead | None
    recent_encounters: list[EncounterSummary]


TimelineKind = Literal["appointment", "encounter", "vitals", "diagnosis", "note", "allergy", "prescription", "lab"]


class TimelineEvent(BaseModel):
    kind: TimelineKind
    occurred_at: datetime
    title: str
    detail: str | None = None
    status: str | None = None
    reference_id: UUID
    encounter_id: UUID | None = None


class Timeline(BaseModel):
    patient_id: UUID
    events: list[TimelineEvent]


# --- The pre-visit summary ------------------------------------------------------------


class FactRead(BaseModel):
    """One row of the record, as a summary cites it and a clinician can open it."""

    reference: str
    kind: str
    title: str
    body: str
    record_id: UUID | None


class PreVisitRead(BaseModel):
    """The record grouped for a doctor about to see the patient, and a note about it.

    `record` is the summary: it is the record itself and is always present. `note` is a model's
    four sentences about it, returned only when every reference in it resolves and every number in
    it appears in a record it cites — and an empty string with a reason when it does not.
    """

    patient_id: UUID
    record: ClinicalSummary
    red_flags: RedFlagsRead | None
    note: str
    written_by_model: bool
    #: nothing_recorded, model_failed, unsupported or invented_a_number. Null when a note is shown.
    unusable: str | None
    #: The records the note cites, in the order cited.
    citations: list[FactRead]
    #: Everything the model was shown, cited or not. No identifiers are in any of it.
    shown: list[FactRead]
    invented_numbers: list[str]
    support: float
    needs_review: bool
    warnings: list[str]
    backend: str
    model: str
    duration_ms: float


class CopilotQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=600, description="What to ask about this patient")


class CopilotRead(BaseModel):
    """An answer about one patient, with the record rows and reference passages it cites.

    The two kinds of citation are returned separately because they mean different things: a row of
    the record is authoritative about this patient and about nothing else, and a corpus passage is
    the reverse. An answer that cites one of each is the useful case, and the one worth seeing.
    """

    question: str
    answer: str
    answered: bool
    #: no_sources, not_in_sources, unsupported, invented_a_number or model_failed. Null when answered.
    unanswered: str | None
    record: list[FactRead]
    reference: list[RetrievedRead]
    #: References of everything the model was shown, cited or not.
    shown: list[str]
    unsupported_numbers: list[str]
    support: float
    needs_review: bool
    warnings: list[str]
    backend: str
    model: str
    duration_ms: float


class ScribeRequest(BaseModel):
    """Rough notes from the consultation, typed or dictated."""

    notes: str = Field(min_length=3, max_length=6000, description="What the doctor wrote, in their own shorthand")


class SuggestedCodeRead(BaseModel):
    """One candidate diagnosis code, as the ICD-10-CM table has it, not as the model worded it."""

    code: str
    description: str
    billable: bool
    rank: int


class DraftNoteRead(BaseModel):
    """A draft SOAP note for the doctor to edit and sign. Nothing here has been saved.

    `written_by_model` is false when no model is installed, in which case the notes come back
    unchanged in `subjective` rather than organised — which is honest and misplaces nothing.
    """

    subjective: str
    objective: str
    assessment: str
    plan: str
    codes: list[SuggestedCodeRead]
    #: Codes the model suggested that are not billable ICD-10-CM codes in this release.
    rejected_codes: list[str]
    written_by_model: bool
    #: nothing_to_organise, model_failed, invented_a_number or nothing_written. Null when drafted.
    withheld: str | None
    invented_numbers: list[str]
    #: What the draft was written from, so it can be read beside its source.
    notes: str
    observations: str
    warnings: list[str]
    backend: str
    model: str
    duration_ms: float

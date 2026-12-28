"""The clinical record: visits (encounters), vital signs, notes, diagnoses and allergies.

Clinical rows are never deleted. Mistakes are marked `entered_in_error`, so the record of what
a clinician saw at the time is preserved.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.assessment import enum_type
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


def _fk(target: str, *, nullable: bool = False, ondelete: str = "RESTRICT", index: bool = True) -> Any:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), index=index, nullable=nullable)


class EncounterStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    FINISHED = "finished"


class Consciousness(StrEnum):
    """ACVPU: alert, or new confusion / responds to voice / to pain / unresponsive."""

    ALERT = "alert"
    NEW_CONFUSION = "new_confusion"
    VOICE = "voice"
    PAIN = "pain"
    UNRESPONSIVE = "unresponsive"


class News2Risk(StrEnum):
    LOW = "low"
    LOW_MEDIUM = "low_medium"  # aggregate 0-4 with a single parameter scoring 3
    MEDIUM = "medium"
    HIGH = "high"


class NoteKind(StrEnum):
    PROGRESS = "progress"
    ADDENDUM = "addendum"


class NoteStatus(StrEnum):
    DRAFT = "draft"
    SIGNED = "signed"


class DiagnosisRank(StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


class ClinicalStatus(StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    ENTERED_IN_ERROR = "entered_in_error"


class AllergyCategory(StrEnum):
    MEDICATION = "medication"
    FOOD = "food"
    ENVIRONMENT = "environment"
    OTHER = "other"


class AllergySeverity(StrEnum):
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


class AllergyStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    ENTERED_IN_ERROR = "entered_in_error"


class Icd10Code(Base):
    """ICD-10-CM (public domain, US National Center for Health Statistics)."""

    __tablename__ = "icd10_codes"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)  # with a dot, e.g. J45.20
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    short_description: Mapped[str] = mapped_column(String(80), nullable=False)
    long_description: Mapped[str] = mapped_column(String(400), nullable=False)
    release: Mapped[str] = mapped_column(String(10), nullable=False)
    # Curated common primary-care codes, ranked first in search.
    is_common: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Encounter(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One visit: opened when the doctor calls the patient in, finished when the visit is completed."""

    __tablename__ = "encounters"

    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id")
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("appointments.id", ondelete="RESTRICT"), unique=True, nullable=True
    )
    practitioner_id: Mapped[uuid.UUID] = _fk("practitioners.id")
    status: Mapped[EncounterStatus] = mapped_column(
        enum_type(EncounterStatus, "encounter_status"), nullable=False, default=EncounterStatus.IN_PROGRESS
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    chief_complaint: Mapped[str | None] = mapped_column(Text, nullable=True)


class VitalSigns(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vital_signs"
    __table_args__ = (
        CheckConstraint("respiratory_rate IS NULL OR respiratory_rate BETWEEN 1 AND 80", name="rr_range"),
        CheckConstraint("spo2 IS NULL OR spo2 BETWEEN 40 AND 100", name="spo2_range"),
        CheckConstraint("temperature_c IS NULL OR temperature_c BETWEEN 25 AND 45", name="temperature_range"),
        CheckConstraint("systolic_bp IS NULL OR systolic_bp BETWEEN 40 AND 300", name="systolic_range"),
        CheckConstraint("diastolic_bp IS NULL OR diastolic_bp BETWEEN 20 AND 200", name="diastolic_range"),
        CheckConstraint("heart_rate IS NULL OR heart_rate BETWEEN 20 AND 300", name="hr_range"),
        CheckConstraint("pain_score IS NULL OR pain_score BETWEEN 0 AND 10", name="pain_range"),
    )

    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id")
    # Vitals taken at triage belong to the appointment; they join the encounter once it opens.
    appointment_id: Mapped[uuid.UUID | None] = _fk("appointments.id", nullable=True)
    encounter_id: Mapped[uuid.UUID | None] = _fk("encounters.id", nullable=True)
    recorded_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    respiratory_rate: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    spo2: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    on_supplemental_oxygen: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    systolic_bp: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    diastolic_bp: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    heart_rate: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    consciousness: Mapped[Consciousness | None] = mapped_column(
        enum_type(Consciousness, "consciousness_level"), nullable=True
    )
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    pain_score: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # NEWS2 is stored as computed at the time, so later rule changes never rewrite history.
    news2_score: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    news2_risk: Mapped[News2Risk | None] = mapped_column(enum_type(News2Risk, "news2_risk"), nullable=True)
    news2_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    entered_in_error: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ClinicalNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A SOAP progress note, editable by its author until signed; corrections are addenda."""

    __tablename__ = "clinical_notes"
    __table_args__ = (
        CheckConstraint("(kind = 'addendum') = (amends_note_id IS NOT NULL)", name="addendum_target"),
        CheckConstraint("(status = 'signed') = (signed_at IS NOT NULL)", name="signature_time"),
    )

    encounter_id: Mapped[uuid.UUID] = _fk("encounters.id")
    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id")
    author_user_id: Mapped[uuid.UUID] = _fk("users.id")
    author_name: Mapped[str] = mapped_column(String(260), nullable=False)
    kind: Mapped[NoteKind] = mapped_column(enum_type(NoteKind, "note_kind"), nullable=False)
    status: Mapped[NoteStatus] = mapped_column(
        enum_type(NoteStatus, "note_status"), nullable=False, default=NoteStatus.DRAFT
    )
    amends_note_id: Mapped[uuid.UUID | None] = _fk("clinical_notes.id", nullable=True)
    subjective: Mapped[str | None] = mapped_column(Text, nullable=True)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessment: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)  # addenda use free text
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Diagnosis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A coded diagnosis. Active diagnoses across all visits form the patient's problem list."""

    __tablename__ = "diagnoses"
    __table_args__ = (
        # At most one live primary diagnosis per visit.
        Index(
            "uq_diagnoses_primary_per_encounter",
            "encounter_id",
            unique=True,
            postgresql_where=text("rank = 'primary' AND clinical_status <> 'entered_in_error'"),
            sqlite_where=text("rank = 'primary' AND clinical_status <> 'entered_in_error'"),
        ),
        CheckConstraint("resolved_on IS NULL OR onset_on IS NULL OR resolved_on >= onset_on", name="date_order"),
    )

    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id")
    encounter_id: Mapped[uuid.UUID] = _fk("encounters.id")
    code: Mapped[str] = mapped_column(String(10), ForeignKey("icd10_codes.code", ondelete="RESTRICT"), index=True)
    description: Mapped[str] = mapped_column(String(400), nullable=False)  # snapshot of the code text
    rank: Mapped[DiagnosisRank] = mapped_column(enum_type(DiagnosisRank, "diagnosis_rank"), nullable=False)
    clinical_status: Mapped[ClinicalStatus] = mapped_column(
        enum_type(ClinicalStatus, "clinical_status"), nullable=False, default=ClinicalStatus.ACTIVE
    )
    # Chronic conditions stay on the problem list after the visit; acute ones resolve with it.
    is_chronic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    onset_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    resolved_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Allergy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "allergies"

    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id")
    substance: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[AllergyCategory] = mapped_column(enum_type(AllergyCategory, "allergy_category"), nullable=False)
    # For medication allergies: a formulary drug code or drug class, used by prescribing checks.
    drug_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    drug_class: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reaction: Mapped[str | None] = mapped_column(String(300), nullable=True)
    severity: Mapped[AllergySeverity | None] = mapped_column(
        enum_type(AllergySeverity, "allergy_severity"), nullable=True
    )
    status: Mapped[AllergyStatus] = mapped_column(
        enum_type(AllergyStatus, "allergy_status"), nullable=False, default=AllergyStatus.ACTIVE
    )
    recorded_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)


class EmergencyAccessGrant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """'Break the glass': time-limited access to a record outside a care relationship, with a reason."""

    __tablename__ = "emergency_access_grants"
    __table_args__ = (CheckConstraint("expires_at > granted_at", name="expiry_order"),)

    user_id: Mapped[uuid.UUID] = _fk("users.id")
    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)

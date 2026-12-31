"""Prescriptions and the safety alerts raised when they were written.

Every alert is stored with the prescription it was raised for, including the ones a prescriber
overrode, so alert burden and override rates can be measured. Prescriptions are never deleted:
they are stopped, or marked as entered in error.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Index, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.assessment import enum_type
from app.models.clinical import _fk
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class PrescriptionStatus(StrEnum):
    ACTIVE = "active"
    STOPPED = "stopped"
    ENTERED_IN_ERROR = "entered_in_error"


class AlertKind(StrEnum):
    ALLERGY = "allergy"
    INTERACTION = "interaction"
    DUPLICATE = "duplicate"
    CAUTION = "caution"


class AlertSeverity(StrEnum):
    CONTRAINDICATED = "contraindicated"  # refused
    MAJOR = "major"  # needs a reason to continue
    MODERATE = "moderate"  # for information


class Prescription(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "prescriptions"
    __table_args__ = (
        CheckConstraint("duration_days IS NULL OR duration_days BETWEEN 1 AND 365", name="duration_range"),
        CheckConstraint("end_on IS NULL OR end_on >= start_on", name="date_order"),
        CheckConstraint("status = 'active' OR stop_reason IS NOT NULL", name="stop_reason"),
        Index("ix_prescriptions_patient_status", "patient_id", "status"),
    )

    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id", index=False)
    encounter_id: Mapped[uuid.UUID] = _fk("encounters.id")
    prescriber_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)
    # The formulary lives in data/formulary; the name is kept so the record reads the same if it changes.
    drug_code: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    drug_name: Mapped[str] = mapped_column(String(160), nullable=False)
    formulary_version: Mapped[str] = mapped_column(String(20), nullable=False)
    strength: Mapped[str] = mapped_column(String(80), nullable=False)
    form: Mapped[str] = mapped_column(String(80), nullable=False)
    route: Mapped[str] = mapped_column(String(40), nullable=False)
    dose: Mapped[str] = mapped_column(String(80), nullable=False)
    frequency: Mapped[str] = mapped_column(String(80), nullable=False)
    duration_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    quantity: Mapped[str | None] = mapped_column(String(80), nullable=True)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_on: Mapped[date] = mapped_column(Date, nullable=False)
    end_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[PrescriptionStatus] = mapped_column(
        enum_type(PrescriptionStatus, "prescription_status"), nullable=False, default=PrescriptionStatus.ACTIVE
    )
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)


class PrescriptionAlert(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "prescription_alerts"

    prescription_id: Mapped[uuid.UUID] = _fk("prescriptions.id")
    kind: Mapped[AlertKind] = mapped_column(enum_type(AlertKind, "prescription_alert_kind"), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(
        enum_type(AlertSeverity, "prescription_alert_severity"), index=True, nullable=False
    )
    # An interaction rule id from the formulary, or a fixed name such as "allergy-same-class".
    rule: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    advice: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_prescription_id: Mapped[uuid.UUID | None] = _fk(
        "prescriptions.id", nullable=True, ondelete="SET NULL", index=False
    )
    related_allergy_id: Mapped[uuid.UUID | None] = _fk("allergies.id", nullable=True, ondelete="SET NULL", index=False)
    overridden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

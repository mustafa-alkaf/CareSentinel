"""Laboratory orders and results.

A result is flagged against the reference range that applied to this patient when it was
recorded, and the range is stored with it. Patients see results only after a doctor has
reviewed them, so nobody reads an abnormal result before their clinician has.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, Index, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.assessment import enum_type
from app.models.clinical import _fk
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class LabOrderStatus(StrEnum):
    ORDERED = "ordered"
    COLLECTED = "collected"
    RESULTED = "resulted"
    CANCELLED = "cancelled"


class LabPriority(StrEnum):
    ROUTINE = "routine"
    URGENT = "urgent"


class ResultFlag(StrEnum):
    NORMAL = "normal"
    LOW = "low"
    HIGH = "high"
    CRITICAL_LOW = "critical_low"
    CRITICAL_HIGH = "critical_high"


class LabOrder(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "lab_orders"
    __table_args__ = (
        CheckConstraint("status <> 'cancelled' OR cancel_reason IS NOT NULL", name="cancel_reason"),
        CheckConstraint("reviewed_at IS NULL OR status = 'resulted'", name="review_needs_results"),
        Index("ix_lab_orders_patient_status", "patient_id", "status"),
    )

    patient_id: Mapped[uuid.UUID] = _fk("patient_profiles.id", index=False)
    encounter_id: Mapped[uuid.UUID] = _fk("encounters.id")
    ordered_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)
    # The catalogue lives in data/labs; the name is kept so the record reads the same if it changes.
    panel_code: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    panel_name: Mapped[str] = mapped_column(String(160), nullable=False)
    catalogue_version: Mapped[str] = mapped_column(String(20), nullable=False)
    priority: Mapped[LabPriority] = mapped_column(
        enum_type(LabPriority, "lab_priority"), nullable=False, default=LabPriority.ROUTINE
    )
    status: Mapped[LabOrderStatus] = mapped_column(
        enum_type(LabOrderStatus, "lab_order_status"), nullable=False, default=LabOrderStatus.ORDERED
    )
    clinical_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resulted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A doctor's review: the patient sees the results only once this is set.
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class LabResult(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "lab_results"
    __table_args__ = (
        CheckConstraint("value IS NOT NULL OR text_value IS NOT NULL", name="has_a_value"),
        Index("uq_lab_results_order_analyte", "order_id", "analyte_code", unique=True),
    )

    order_id: Mapped[uuid.UUID] = _fk("lab_orders.id")
    analyte_code: Mapped[str] = mapped_column(String(80), nullable=False)
    analyte_name: Mapped[str] = mapped_column(String(160), nullable=False)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    text_value: Mapped[str | None] = mapped_column(String(300), nullable=True)
    unit: Mapped[str] = mapped_column(String(40), nullable=False)
    decimals: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    flag: Mapped[ResultFlag] = mapped_column(
        enum_type(ResultFlag, "lab_result_flag"), index=True, nullable=False, default=ResultFlag.NORMAL
    )
    # The range this result was judged against, kept so the record reads the same later.
    reference_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    reference_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    reference_text: Mapped[str | None] = mapped_column(String(80), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL", index=False)
    entered_in_error: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

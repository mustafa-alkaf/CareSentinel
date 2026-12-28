"""Clinically reviewed knowledge catalog models."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ReviewStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    RETIRED = "retired"


class Symptom(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "symptoms"

    code: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(240), unique=True, nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(240), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Condition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conditions"

    code: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(240), unique=True, nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(240), index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    clinical_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    review_status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus, name="review_status", values_callable=lambda e: [x.value for x in e]),
        nullable=False,
        default=ReviewStatus.DRAFT,
    )
    source_file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_identifier: Mapped[str | None] = mapped_column(String(120), nullable=True)
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_version: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ConditionAlias(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "condition_aliases"

    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(240), nullable=False)
    normalized_alias: Mapped[str] = mapped_column(String(240), unique=True, index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ConditionSymptom(Base):
    __tablename__ = "condition_symptoms"
    __table_args__ = (
        UniqueConstraint("condition_id", "symptom_id", name="uq_condition_symptoms_condition_symptom"),
        CheckConstraint("weight IS NULL OR weight >= 0", name="weight_nonnegative"),
    )

    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="CASCADE"), primary_key=True
    )
    symptom_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("symptoms.id", ondelete="RESTRICT"), primary_key=True
    )
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_common: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_red_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ConditionPrecaution(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "condition_precautions"
    __table_args__ = (UniqueConstraint("condition_id", "position", name="uq_condition_precautions_position"),)

    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="CASCADE"), nullable=False
    )
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class MedicationKnowledge(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "medication_knowledge"
    __table_args__ = (UniqueConstraint("normalized_name", name="uq_medication_knowledge_normalized_name"),)

    code: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(240), index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    safety_information: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ConditionMedication(Base):
    __tablename__ = "condition_medications"
    __table_args__ = (
        UniqueConstraint(
            "condition_id",
            "medication_id",
            "relationship_type",
            name="uq_condition_medications_relationship",
        ),
    )

    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="CASCADE"), primary_key=True
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_knowledge.id", ondelete="RESTRICT"), primary_key=True
    )
    relationship_type: Mapped[str] = mapped_column(String(80), primary_key=True, default="dataset_reference")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class DietRecommendation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "diet_recommendations"
    __table_args__ = (UniqueConstraint("condition_id", "position", name="uq_diet_recommendations_position"),)

    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="CASCADE"), nullable=False
    )
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class WorkoutRecommendation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workout_recommendations"
    __table_args__ = (UniqueConstraint("condition_id", "position", name="uq_workout_recommendations_position"),)

    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="CASCADE"), nullable=False
    )
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)

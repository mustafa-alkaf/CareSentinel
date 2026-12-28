"""Patient assessment, prediction, and triage records."""

import uuid
from datetime import datetime
from enum import Enum as PythonEnum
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
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


def enum_type(enum_class: type[PythonEnum], name: str) -> Enum:
    return Enum(enum_class, name=name, values_callable=lambda values: [item.value for item in values])


class AssessmentStatus(StrEnum):
    STARTED = "started"
    COMPLETED = "completed"
    ABANDONED = "abandoned"
    FAILED = "failed"


class AssessmentSymptomSource(StrEnum):
    USER = "user"
    CLINICIAN = "clinician"
    IMPORT = "import"
    DEVICE = "device"


class PredictionResultStatus(StrEnum):
    COMPLETED = "completed"
    INSUFFICIENT_INFORMATION = "insufficient_information"
    FAILED = "failed"


class UrgencyLevel(StrEnum):
    ROUTINE = "routine"
    SOON = "soon"
    URGENT = "urgent"
    EMERGENCY = "emergency"


class Assessment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "assessments"

    patient_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patient_profiles.id", ondelete="SET NULL"), nullable=True
    )
    session_identifier: Mapped[str | None] = mapped_column(String(160), index=True, nullable=True)
    status: Mapped[AssessmentStatus] = mapped_column(
        enum_type(AssessmentStatus, "assessment_status"), nullable=False, default=AssessmentStatus.STARTED
    )
    raw_input: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    input_source: Mapped[str] = mapped_column(String(40), nullable=False, default="web")
    request_identifier: Mapped[str | None] = mapped_column(String(160), index=True, nullable=True)
    disclaimer_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class AssessmentSymptom(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "assessment_symptoms"
    __table_args__ = (
        CheckConstraint("severity IS NULL OR (severity >= 0 AND severity <= 10)", name="severity_range"),
        CheckConstraint("duration_value IS NULL OR duration_value >= 0", name="duration_nonnegative"),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False
    )
    symptom_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("symptoms.id", ondelete="SET NULL"), nullable=True
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_text: Mapped[str] = mapped_column(String(240), nullable=False)
    severity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source: Mapped[AssessmentSymptomSource] = mapped_column(
        enum_type(AssessmentSymptomSource, "assessment_symptom_source"),
        nullable=False,
        default=AssessmentSymptomSource.USER,
    )
    is_recognized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    input_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suggested_correction: Mapped[str | None] = mapped_column(String(240), nullable=True)


class PredictionResult(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "prediction_results"
    __table_args__ = (
        CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="confidence_range"),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True
    )
    predicted_condition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="SET NULL"), nullable=True
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    result_status: Mapped[PredictionResultStatus] = mapped_column(
        enum_type(PredictionResultStatus, "prediction_result_status"), nullable=False
    )
    insufficient_information: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    raw_model_output: Mapped[str | None] = mapped_column(String(240), nullable=True)
    resolved_alias: Mapped[str | None] = mapped_column(String(240), nullable=True)
    model_version_text: Mapped[str | None] = mapped_column(String(80), nullable=True)
    dataset_version_text: Mapped[str | None] = mapped_column(String(80), nullable=True)
    inference_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)


class PredictionCandidate(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "prediction_candidates"
    __table_args__ = (
        UniqueConstraint("prediction_result_id", "rank", name="uq_prediction_candidates_result_rank"),
        CheckConstraint("rank > 0", name="rank_positive"),
        CheckConstraint("probability IS NULL OR (probability >= 0 AND probability <= 1)", name="probability_range"),
    )

    prediction_result_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prediction_results.id", ondelete="CASCADE"), nullable=False
    )
    condition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conditions.id", ondelete="RESTRICT"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)


class TriageResult(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "triage_results"

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False
    )
    urgency_level: Mapped[UrgencyLevel] = mapped_column(enum_type(UrgencyLevel, "urgency_level"), nullable=False)
    triggered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    matched_rules: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

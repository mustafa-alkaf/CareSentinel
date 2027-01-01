"""Import every model so Alembic can discover complete metadata."""

# ruff: noqa: F401

from app.models.assessment import (
    Assessment,
    AssessmentStatus,
    AssessmentSymptom,
    AssessmentSymptomSource,
    PredictionCandidate,
    PredictionResult,
    PredictionResultStatus,
    TriageResult,
    UrgencyLevel,
)
from app.models.audit import AuditEvent
from app.models.clinic import (
    ACTIVE_APPOINTMENT_STATUSES,
    Appointment,
    AppointmentSource,
    AppointmentStatus,
    AppointmentUrgency,
    Department,
    Practitioner,
    PractitionerRole,
    PractitionerSchedule,
)
from app.models.clinical import (
    Allergy,
    AllergyCategory,
    AllergySeverity,
    AllergyStatus,
    ClinicalNote,
    ClinicalStatus,
    Consciousness,
    Diagnosis,
    DiagnosisRank,
    EmergencyAccessGrant,
    Encounter,
    EncounterStatus,
    Icd10Code,
    News2Risk,
    NoteKind,
    NoteStatus,
    VitalSigns,
)
from app.models.clinical_knowledge import (
    Condition,
    ConditionAlias,
    ConditionMedication,
    ConditionPrecaution,
    ConditionSymptom,
    DietRecommendation,
    MedicationKnowledge,
    ReviewStatus,
    Symptom,
    WorkoutRecommendation,
)
from app.models.governance import Consent, ConsentType, DatasetVersion, InferenceLog, LlmCall, ModelVersion
from app.models.identity import PatientProfile, Role, User, UserRole
from app.models.knowledge import KnowledgeChunk
from app.models.labs import LabOrder, LabOrderStatus, LabPriority, LabResult, ResultFlag
from app.models.medication import AlertKind, AlertSeverity, Prescription, PrescriptionAlert, PrescriptionStatus
from app.models.surveillance import (
    ALL_PRESENTATIONS,
    ALL_SOURCES,
    EventSource,
    OutbreakSignal,
    SurveillanceEvent,
)

__all__ = [name for name in globals() if not name.startswith("_")]

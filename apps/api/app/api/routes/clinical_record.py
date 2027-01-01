"""A patient's clinical record: summary, timeline, vitals, allergies, problems and access.

Staff routes check the care relationship on every request (see services/clinical_access.py).
Patients read their own record under /patients/me; they cannot change it.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.clinical_support import clinical_errors, clinical_patient, load_patient
from app.api.deps import AssistantRateLimit, CurrentPrincipal, CurrentUserId, DbSession, LlmGateway, require_roles
from app.core.security import Role
from app.models.clinical import Allergy, Diagnosis, Encounter, VitalSigns
from app.models.labs import LabOrder
from app.models.medication import Prescription
from app.schemas.clinical import (
    AccessRead,
    AllergyCreate,
    AllergyList,
    AllergyRead,
    AllergyUpdate,
    ClinicalSummary,
    CopilotQuestion,
    CopilotRead,
    DiagnosisRead,
    DiagnosisUpdate,
    EmergencyAccessCreate,
    EmergencyAccessRead,
    EncounterSummary,
    FactRead,
    PreVisitRead,
    Timeline,
    VitalSignsCreate,
    VitalSignsRead,
)
from app.schemas.knowledge import retrieved_read
from app.schemas.labs import LabOrderRead
from app.schemas.medication import PrescriptionRead, PrescriptionUpdate
from app.services import clinical, clinical_views, copilot, prescribing, previsit
from app.services import patients as patient_service
from app.services.clinical_access import decide, grant_emergency_access
from app.services.emergency_access import present_grants
from app.services.notifications import queue_notifier
from app.services.scheduling import local_date

router = APIRouter(prefix="/patients", tags=["clinical record"])
patient_only = Depends(require_roles(Role.PATIENT))
clinicians = Depends(require_roles(Role.DOCTOR, Role.NURSE))


# --- The signed-in patient's own record (declared before /{patient_id}) ---------------


def _own(db: DbSession, user_id: UUID):
    patient = patient_service.patient_for_user(db, user_id)
    if patient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Complete your patient profile first")
    return patient


@router.get("/me/clinical-summary", response_model=ClinicalSummary, dependencies=[patient_only])
def my_summary(db: DbSession, user_id: CurrentUserId) -> ClinicalSummary:
    # Laboratory results reach the patient only once a doctor has reviewed them.
    return clinical_views.summary(db, _own(db, user_id), reviewed_results_only=True)


@router.get("/me/timeline", response_model=Timeline, dependencies=[patient_only])
def my_timeline(db: DbSession, user_id: CurrentUserId, limit: int = Query(200, ge=1, le=500)) -> Timeline:
    return clinical_views.timeline(db, _own(db, user_id), limit, reviewed_results_only=True)


# --- Access ---------------------------------------------------------------------------


@router.get("/{patient_id}/access", response_model=AccessRead)
def access(patient_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId) -> AccessRead:
    """Whether the caller can open this patient's clinical record, and if not, whether they may break the glass."""
    load_patient(db, patient_id)
    decision = decide(db, principal, user_id, patient_id)
    return AccessRead(
        basis=decision.basis.value if decision.basis else None,
        can_request_emergency=decision.can_request_emergency,
        emergency_expires_at=decision.emergency_expires_at,
    )


@router.post("/{patient_id}/emergency-access", response_model=EmergencyAccessRead, status_code=201)
def request_emergency_access(
    patient_id: UUID,
    payload: EmergencyAccessCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
) -> EmergencyAccessRead:
    load_patient(db, patient_id)
    with clinical_errors(db):
        grant = grant_emergency_access(db, principal, user_id, patient_id, payload.reason)
    db.commit()
    return present_grants(db, [grant])[0]


# --- Summary and timeline -------------------------------------------------------------


@router.get("/{patient_id}/pre-visit", response_model=PreVisitRead, dependencies=[clinicians, AssistantRateLimit])
def pre_visit(
    patient_id: UUID,
    db: DbSession,
    gateway: LlmGateway,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
) -> PreVisitRead:
    """The record grouped for the thirty seconds before a consultation, and a note about it.

    The note is returned only if every reference in it resolves to a record it was given and every
    number in it appears in one of those records; otherwise the grouped record is returned on its
    own with the reason. No identifier reaches the model: the facts hold no name, date of birth or
    record number, because the clinician already knows who they are looking at.
    """
    patient = clinical_patient(db, principal, user_id, patient_id)
    summary = previsit.summarise_before_visit(db, gateway, patient)
    return PreVisitRead(
        patient_id=summary.patient_id,
        record=summary.record,
        red_flags=summary.red_flags,
        note=summary.note,
        written_by_model=summary.written_by_model,
        unusable=summary.unusable.value if summary.unusable else None,
        citations=[_fact_read(fact) for fact in summary.citations],
        shown=[_fact_read(fact) for fact in summary.shown],
        invented_numbers=list(summary.invented_numbers),
        support=round(summary.support, 3),
        needs_review=summary.needs_review,
        warnings=list(summary.warnings),
        backend=summary.backend,
        model=summary.model,
        duration_ms=round(summary.duration_ms, 1),
    )


def _fact_read(fact: previsit.Fact) -> FactRead:
    return FactRead(
        reference=fact.reference,
        kind=fact.kind,
        title=fact.title,
        body=fact.body,
        record_id=fact.record_id,
    )


@router.post("/{patient_id}/copilot", response_model=CopilotRead, dependencies=[clinicians, AssistantRateLimit])
def copilot_answer(
    patient_id: UUID,
    payload: CopilotQuestion,
    db: DbSession,
    gateway: LlmGateway,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
) -> CopilotRead:
    """Answer a question about this patient from the reference data and their record together.

    The two halves are cited separately, because they are authoritative for different things: a
    row of the record is the only source for anything about this patient, and a corpus passage is
    the only source for anything general. An answer resting on the record that states a figure the
    record does not hold is refused rather than flagged.
    """
    patient = clinical_patient(db, principal, user_id, patient_id)
    answered = copilot.ask_about_patient(db, gateway, patient, payload.question)
    return CopilotRead(
        question=answered.question,
        answer=answered.answer,
        answered=answered.answered,
        unanswered=answered.unanswered.value if answered.unanswered else None,
        record=[_fact_read(fact) for fact in answered.record],
        reference=[retrieved_read(item) for item in answered.reference],
        shown=list(answered.shown),
        unsupported_numbers=list(answered.unsupported_numbers),
        support=round(answered.support, 3),
        needs_review=answered.needs_review,
        warnings=list(answered.warnings),
        backend=answered.backend,
        model=answered.model,
        duration_ms=round(answered.duration_ms, 1),
    )


@router.get("/{patient_id}/clinical-summary", response_model=ClinicalSummary, dependencies=[clinicians])
def summary(patient_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return clinical_views.summary(db, clinical_patient(db, principal, user_id, patient_id))


@router.get("/{patient_id}/timeline", response_model=Timeline, dependencies=[clinicians])
def timeline(
    patient_id: UUID,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
    limit: int = Query(200, ge=1, le=500),
):
    return clinical_views.timeline(db, clinical_patient(db, principal, user_id, patient_id), limit)


@router.get("/{patient_id}/encounters", response_model=list[EncounterSummary], dependencies=[clinicians])
def encounters(patient_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    patient = clinical_patient(db, principal, user_id, patient_id)
    rows = db.scalars(
        select(Encounter).where(Encounter.patient_id == patient.id).order_by(Encounter.started_at.desc())
    ).all()
    return clinical_views.encounter_summaries(db, list(rows))


# --- Vital signs ----------------------------------------------------------------------


@router.post("/{patient_id}/vitals", response_model=VitalSignsRead, status_code=201, dependencies=[clinicians])
def record_vitals(
    patient_id: UUID, payload: VitalSignsCreate, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    patient = clinical_patient(db, principal, user_id, patient_id)
    with clinical_errors(db):
        vitals = clinical.record_vitals(db, patient, payload, user_id)
    db.commit()
    if payload.appointment_id is not None:
        # The waiting-room board shows each patient's latest NEWS2.
        queue_notifier.publish(local_date(vitals.recorded_at))
    return clinical.present_vitals(db, [vitals])[0]


@router.get("/{patient_id}/vitals", response_model=list[VitalSignsRead], dependencies=[clinicians])
def list_vitals(
    patient_id: UUID,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
    limit: int = Query(50, ge=1, le=500),
):
    patient = clinical_patient(db, principal, user_id, patient_id)
    rows = db.scalars(
        select(VitalSigns)
        .where(VitalSigns.patient_id == patient.id, VitalSigns.entered_in_error.is_(False))
        .order_by(VitalSigns.recorded_at.desc())
        .limit(limit)
    ).all()
    return clinical.present_vitals(db, rows)


# --- Allergies ------------------------------------------------------------------------


@router.get("/{patient_id}/allergies", response_model=AllergyList, dependencies=[clinicians])
def list_allergies(patient_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return clinical_views.allergy_list(db, clinical_patient(db, principal, user_id, patient_id))


@router.post("/{patient_id}/allergies", response_model=AllergyRead, status_code=201, dependencies=[clinicians])
def add_allergy(
    patient_id: UUID, payload: AllergyCreate, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    patient = clinical_patient(db, principal, user_id, patient_id)
    with clinical_errors(db):
        allergy = clinical.add_allergy(db, patient, payload, user_id)
    db.commit()
    return AllergyRead.model_validate(allergy)


@router.post("/{patient_id}/allergies/reviewed", response_model=AllergyList, dependencies=[clinicians])
def confirm_reviewed(patient_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    """Confirm the list with the patient. With no allergies listed this records 'no known allergies'."""
    patient = clinical_patient(db, principal, user_id, patient_id)
    clinical.confirm_allergies_reviewed(db, patient)
    db.commit()
    return clinical_views.allergy_list(db, patient)


@router.patch("/{patient_id}/allergies/{allergy_id}", response_model=AllergyRead, dependencies=[clinicians])
def update_allergy(
    patient_id: UUID,
    allergy_id: UUID,
    payload: AllergyUpdate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    patient = clinical_patient(db, principal, user_id, patient_id)
    allergy = db.get(Allergy, allergy_id)
    if allergy is None or allergy.patient_id != patient.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allergy not found")
    with clinical_errors(db):
        clinical.update_allergy(allergy, payload)
    db.commit()
    return AllergyRead.model_validate(allergy)


# --- Problem list ---------------------------------------------------------------------


@router.patch("/{patient_id}/diagnoses/{diagnosis_id}", response_model=DiagnosisRead, dependencies=[clinicians])
def update_diagnosis(
    patient_id: UUID,
    diagnosis_id: UUID,
    payload: DiagnosisUpdate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    patient = clinical_patient(db, principal, user_id, patient_id, doctor_only=True)
    diagnosis = db.get(Diagnosis, diagnosis_id)
    if diagnosis is None or diagnosis.patient_id != patient.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Diagnosis not found")
    with clinical_errors(db):
        clinical.update_diagnosis(db, diagnosis, payload)
    db.commit()
    read = DiagnosisRead.model_validate(diagnosis)
    return read


# --- Prescriptions --------------------------------------------------------------------


@router.get("/{patient_id}/prescriptions", response_model=list[PrescriptionRead], dependencies=[clinicians])
def list_prescriptions(
    patient_id: UUID,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
    current_only: bool = Query(False, description="Only prescriptions that are active and have not run out"),
):
    patient = clinical_patient(db, principal, user_id, patient_id)
    if current_only:
        return clinical_views.current_medications(db, patient.id)
    rows = db.scalars(
        select(Prescription).where(Prescription.patient_id == patient.id).order_by(Prescription.issued_at.desc())
    )
    return clinical_views.prescription_reads(db, list(rows))


@router.patch(
    "/{patient_id}/prescriptions/{prescription_id}", response_model=PrescriptionRead, dependencies=[clinicians]
)
def stop_prescription(
    patient_id: UUID,
    prescription_id: UUID,
    payload: PrescriptionUpdate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    patient = clinical_patient(db, principal, user_id, patient_id, doctor_only=True)
    prescription = db.get(Prescription, prescription_id)
    if prescription is None or prescription.patient_id != patient.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prescription not found")
    with clinical_errors(db):
        prescribing.stop(prescription, payload, user_id)
    db.commit()
    return clinical_views.prescription_reads(db, [prescription])[0]


# --- Laboratory tests -----------------------------------------------------------------


@router.get("/{patient_id}/lab-orders", response_model=list[LabOrderRead], dependencies=[clinicians])
def list_lab_orders(patient_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    patient = clinical_patient(db, principal, user_id, patient_id)
    rows = db.scalars(select(LabOrder).where(LabOrder.patient_id == patient.id).order_by(LabOrder.ordered_at.desc()))
    return clinical_views.lab_order_reads(db, list(rows))

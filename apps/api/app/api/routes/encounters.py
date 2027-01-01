"""The visit workspace: an encounter with its vitals, notes, diagnoses and prescriptions.

Doctors and nurses caring for the patient can read a visit, take vital signs and write notes.
Only doctors record diagnoses, prescribe or change the presenting complaint.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.clinical_support import clinical_errors, clinical_patient, current_user
from app.api.deps import AssistantRateLimit, CurrentPrincipal, CurrentUserId, DbSession, LlmGateway, require_roles
from app.core.security import Principal, Role
from app.models.clinical import ClinicalNote, Encounter
from app.schemas.clinical import (
    AddendumCreate,
    ChiefComplaintUpdate,
    DiagnosisCreate,
    DiagnosisRead,
    DraftNoteRead,
    EncounterRead,
    NoteRead,
    NoteWrite,
    ScribeRequest,
    SuggestedCodeRead,
)
from app.schemas.labs import LabOrderCreate, LabOrderRead
from app.schemas.medication import (
    AlertRead,
    PrescriptionCheck,
    PrescriptionCreate,
    PrescriptionDraft,
    PrescriptionRead,
)
from app.services import clinical, labs, prescribing, scribe
from app.services.clinical_views import encounter_detail
from app.services.formulary import get_formulary
from app.services.lab_catalogue import get_catalogue

router = APIRouter(
    prefix="/encounters", tags=["clinical record"], dependencies=[Depends(require_roles(Role.DOCTOR, Role.NURSE))]
)


def _encounter(
    db: DbSession, encounter_id: UUID, principal: Principal, user_id: UUID, *, doctor_only: bool = False
) -> Encounter:
    encounter = db.get(Encounter, encounter_id)
    if encounter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Visit not found")
    clinical_patient(db, principal, user_id, encounter.patient_id, doctor_only=doctor_only)
    return encounter


def _note(db: DbSession, encounter: Encounter, note_id: UUID) -> ClinicalNote:
    note = db.get(ClinicalNote, note_id)
    if note is None or note.encounter_id != encounter.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Note not found")
    return note


def _note_read(db: DbSession, encounter: Encounter, note: ClinicalNote, user_id: UUID) -> NoteRead:
    db.commit()
    detail = encounter_detail(db, encounter, user_id)
    return next(n for n in detail.notes if n.id == note.id)


@router.get("/{encounter_id}", response_model=EncounterRead)
def read_encounter(encounter_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return encounter_detail(db, _encounter(db, encounter_id, principal, user_id), user_id)


@router.patch("/{encounter_id}", response_model=EncounterRead)
def update_encounter(
    encounter_id: UUID,
    payload: ChiefComplaintUpdate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    encounter = _encounter(db, encounter_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        clinical.require_open(encounter)
    encounter.chief_complaint = payload.chief_complaint
    db.commit()
    return encounter_detail(db, encounter, user_id)


# --- Notes ----------------------------------------------------------------------------


@router.post("/{encounter_id}/notes", response_model=NoteRead, status_code=201)
def create_note(
    encounter_id: UUID, payload: NoteWrite, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    encounter = _encounter(db, encounter_id, principal, user_id)
    with clinical_errors(db):
        note = clinical.create_note(db, encounter, current_user(db, user_id), payload)
    return _note_read(db, encounter, note, user_id)


@router.post("/{encounter_id}/scribe", response_model=DraftNoteRead, dependencies=[AssistantRateLimit])
def scribe_draft(
    encounter_id: UUID,
    payload: ScribeRequest,
    db: DbSession,
    gateway: LlmGateway,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
) -> DraftNoteRead:
    """Organise rough notes into a draft SOAP note and suggest diagnosis codes. Saves nothing.

    Every number in the draft must appear in the notes or in the observations already recorded for
    this visit; a draft stating one that does not is discarded, because the doctor would be the one
    signing it. Every suggested code is looked up in ICD-10-CM and dropped if it is not a billable
    code there, and the description shown is the table's rather than the model's wording of it.

    Saving goes through the ordinary notes and diagnoses endpoints, under their own rules.
    """
    encounter = _encounter(db, encounter_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        clinical.require_open(encounter)
    drafted = scribe.draft_note(db, gateway, encounter, payload.notes)
    return DraftNoteRead(
        subjective=drafted.subjective,
        objective=drafted.objective,
        assessment=drafted.assessment,
        plan=drafted.plan,
        codes=[
            SuggestedCodeRead(code=code.code, description=code.description, billable=code.billable, rank=code.rank)
            for code in drafted.codes
        ],
        rejected_codes=list(drafted.rejected_codes),
        written_by_model=drafted.written_by_model,
        withheld=drafted.withheld.value if drafted.withheld else None,
        invented_numbers=list(drafted.invented_numbers),
        notes=drafted.notes,
        observations=drafted.observations,
        warnings=list(drafted.warnings),
        backend=drafted.backend,
        model=drafted.model,
        duration_ms=round(drafted.duration_ms, 1),
    )


@router.put("/{encounter_id}/notes/{note_id}", response_model=NoteRead)
def update_note(
    encounter_id: UUID,
    note_id: UUID,
    payload: NoteWrite,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    encounter = _encounter(db, encounter_id, principal, user_id)
    note = _note(db, encounter, note_id)
    with clinical_errors(db):
        clinical.update_note(note, user_id, payload)
    return _note_read(db, encounter, note, user_id)


@router.post("/{encounter_id}/notes/{note_id}/sign", response_model=NoteRead)
def sign_note(encounter_id: UUID, note_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    encounter = _encounter(db, encounter_id, principal, user_id)
    note = _note(db, encounter, note_id)
    with clinical_errors(db):
        clinical.sign_note(note, user_id)
    return _note_read(db, encounter, note, user_id)


@router.delete("/{encounter_id}/notes/{note_id}", status_code=204)
def discard_note(encounter_id: UUID, note_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    encounter = _encounter(db, encounter_id, principal, user_id)
    note = _note(db, encounter, note_id)
    with clinical_errors(db):
        clinical.discard_note(db, note, user_id)
    db.commit()
    return Response(status_code=204)


@router.post("/{encounter_id}/notes/{note_id}/addenda", response_model=NoteRead, status_code=201)
def add_addendum(
    encounter_id: UUID,
    note_id: UUID,
    payload: AddendumCreate,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    encounter = _encounter(db, encounter_id, principal, user_id)
    note = _note(db, encounter, note_id)
    with clinical_errors(db):
        addendum = clinical.add_addendum(db, note, current_user(db, user_id), payload.body)
    return _note_read(db, encounter, addendum, user_id)


# --- Diagnoses ------------------------------------------------------------------------


@router.post("/{encounter_id}/diagnoses", response_model=DiagnosisRead, status_code=201)
def add_diagnosis(
    encounter_id: UUID, payload: DiagnosisCreate, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    encounter = _encounter(db, encounter_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        diagnosis = clinical.add_diagnosis(db, encounter, payload, user_id)
    db.commit()
    return next(d for d in encounter_detail(db, encounter, user_id).diagnoses if d.id == diagnosis.id)


# --- Prescriptions --------------------------------------------------------------------


@router.post("/{encounter_id}/prescriptions/check", response_model=PrescriptionCheck)
def check_prescription(
    encounter_id: UUID, payload: PrescriptionDraft, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    """Preview the safety checks. Prescribing runs them again; this call changes nothing."""
    encounter = _encounter(db, encounter_id, principal, user_id, doctor_only=True)
    formulary = get_formulary()
    with clinical_errors(db):
        clinical.require_open(encounter)
        result = prescribing.check(db, formulary, encounter.patient_id, payload)
    return PrescriptionCheck(
        formulary_version=formulary.version,
        blocked=result.blocked,
        override_required=result.override_required,
        alerts=[AlertRead.model_validate(alert, from_attributes=True) for alert in result.alerts],
    )


@router.post("/{encounter_id}/prescriptions", response_model=PrescriptionRead, status_code=201)
def prescribe(
    encounter_id: UUID, payload: PrescriptionCreate, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    encounter = _encounter(db, encounter_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        prescription = prescribing.prescribe(db, get_formulary(), encounter, payload, user_id)
    db.commit()
    return next(p for p in encounter_detail(db, encounter, user_id).prescriptions if p.id == prescription.id)


# --- Laboratory requests --------------------------------------------------------------


@router.post("/{encounter_id}/lab-orders", response_model=LabOrderRead, status_code=201)
def order_lab_panel(
    encounter_id: UUID, payload: LabOrderCreate, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId
):
    encounter = _encounter(db, encounter_id, principal, user_id, doctor_only=True)
    with clinical_errors(db):
        lab_order = labs.order(db, get_catalogue(), encounter, payload, user_id)
    db.commit()
    return next(o for o in encounter_detail(db, encounter, user_id).lab_orders if o.id == lab_order.id)

"""Patient registration and records: staff manage all patients, patients manage their own profile."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, CurrentUserId, DbSession, require_roles
from app.core.security import STAFF_ROLES, Role
from app.models.clinic import Appointment
from app.schemas.clinic import AppointmentRead
from app.schemas.patients import (
    PatientCreate,
    PatientPage,
    PatientRead,
    PatientSelfRegister,
    PatientSummary,
    PatientUpdate,
)
from app.services import patients as service
from app.services.presenters import present_appointments

router = APIRouter(prefix="/patients", tags=["patients"])
staff_only = Depends(require_roles(*STAFF_ROLES))
patient_only = Depends(require_roles(Role.PATIENT))


def _load(db: DbSession, patient_id: UUID):
    try:
        return service.get_patient(db, patient_id)
    except service.PatientNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found") from exc


# --- The signed-in patient's own profile (declared before /{patient_id}) ---------------


@router.get("/me", response_model=PatientRead, dependencies=[patient_only])
def my_profile(db: DbSession, user_id: CurrentUserId) -> PatientRead:
    patient = service.patient_for_user(db, user_id)
    if patient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Complete your patient profile first")
    return service.to_read(patient)


@router.post("/me", response_model=PatientRead, status_code=201, dependencies=[patient_only])
def register_myself(
    payload: PatientSelfRegister, db: DbSession, user_id: CurrentUserId, principal: CurrentPrincipal
) -> PatientRead:
    try:
        patient = service.register_self(db, user_id, principal, payload)
    except service.PatientAlreadyRegisteredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return service.to_read(patient)


@router.put("/me", response_model=PatientRead, dependencies=[patient_only])
def update_my_profile(payload: PatientSelfRegister, db: DbSession, user_id: CurrentUserId) -> PatientRead:
    patient = service.patient_for_user(db, user_id)
    if patient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Complete your patient profile first")
    service.update_patient(patient, payload)
    db.commit()
    return service.to_read(patient)


# --- Staff ---------------------------------------------------------------------------


@router.get("", response_model=PatientPage, dependencies=[staff_only])
def search(
    db: DbSession,
    search: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PatientPage:
    total, rows = service.search_patients(db, search, limit, offset)
    return PatientPage(
        total=total, limit=limit, offset=offset, items=[PatientSummary.model_validate(row) for row in rows]
    )


@router.post("", response_model=PatientRead, status_code=201, dependencies=[staff_only])
def register(payload: PatientCreate, db: DbSession) -> PatientRead:
    patient = service.create_patient(db, payload)
    db.commit()
    return service.to_read(patient)


@router.get("/{patient_id}", response_model=PatientRead, dependencies=[staff_only])
def read(patient_id: UUID, db: DbSession) -> PatientRead:
    return service.to_read(_load(db, patient_id))


@router.patch("/{patient_id}", response_model=PatientRead, dependencies=[staff_only])
def update(patient_id: UUID, payload: PatientUpdate, db: DbSession) -> PatientRead:
    patient = service.update_patient(_load(db, patient_id), payload)
    db.commit()
    return service.to_read(patient)


@router.get("/{patient_id}/appointments", response_model=list[AppointmentRead], dependencies=[staff_only])
def appointments(patient_id: UUID, db: DbSession) -> list[AppointmentRead]:
    patient = _load(db, patient_id)
    rows = db.scalars(
        select(Appointment).where(Appointment.patient_id == patient.id).order_by(Appointment.start_at.desc())
    ).all()
    return present_appointments(db, rows)

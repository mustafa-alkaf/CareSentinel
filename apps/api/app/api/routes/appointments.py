"""Booking and the appointment lifecycle.

Who may do what:
- patients book, view and cancel only their own future appointments;
- front-desk staff (receptionist, nurse, clinic admin) book for any patient, check patients in,
  cancel and record no-shows;
- only the assigned doctor starts and completes a consultation. Starting opens the visit
  (encounter); completing finishes it, and is refused while the doctor has an unsigned note.
Patients asking for someone else's appointment get 404, so they learn nothing about it.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentPrincipal, CurrentUserId, DbSession, get_current_principal, require_roles
from app.core.security import FRONT_DESK_ROLES, STAFF_ROLES, Principal, Role
from app.core.time import as_utc, utc_now
from app.models.clinic import Appointment, AppointmentSource, AppointmentStatus
from app.models.identity import PatientProfile
from app.schemas.clinic import AppointmentCancel, AppointmentCreate, AppointmentRead
from app.services import clinical, surveillance
from app.services import patients as patient_service
from app.services.directory import practitioner_for_user
from app.services.notifications import queue_notifier
from app.services.presenters import present_appointments
from app.services.scheduling import SchedulingError, book_appointment, local_date, transition

router = APIRouter(prefix="/appointments", tags=["appointments"], dependencies=[Depends(get_current_principal)])
MAX_UPCOMING_FOR_PATIENT = 5


def _is_staff(principal: Principal) -> bool:
    return principal.has_any_role(*STAFF_ROLES)


def _own_patient(db: DbSession, user_id: UUID) -> PatientProfile:
    patient = patient_service.patient_for_user(db, user_id)
    if patient is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Complete your patient profile before booking")
    return patient


def _visible_appointment(db: DbSession, appointment_id: UUID, principal: Principal, user_id: UUID) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found")
    if _is_staff(principal):
        return appointment
    own = patient_service.patient_for_user(db, user_id)
    if own is None or appointment.patient_id != own.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found")
    return appointment


def _present_one(db: DbSession, appointment: Appointment) -> AppointmentRead:
    return present_appointments(db, [appointment])[0]


def _commit_and_notify(db: DbSession, appointment: Appointment) -> AppointmentRead:
    db.commit()
    queue_notifier.publish(local_date(appointment.start_at))
    return _present_one(db, appointment)


@router.post("", response_model=AppointmentRead, status_code=201)
def book(payload: AppointmentCreate, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    if principal.has_any_role(*FRONT_DESK_ROLES):
        if payload.patient_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "patient_id is required when staff book")
        try:
            patient = patient_service.get_patient(db, payload.patient_id)
        except patient_service.PatientNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found") from exc
        source = AppointmentSource.RECEPTION
    elif principal.has_any_role(Role.PATIENT):
        patient = _own_patient(db, user_id)
        upcoming = db.scalars(
            select(Appointment.id).where(
                Appointment.patient_id == patient.id,
                Appointment.status == AppointmentStatus.BOOKED,
                Appointment.start_at > utc_now(),
            )
        ).all()
        if len(upcoming) >= MAX_UPCOMING_FOR_PATIENT:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "You already have the maximum number of upcoming appointments"
            )
        source = AppointmentSource.PATIENT_PORTAL
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
    try:
        appointment = book_appointment(
            db,
            patient=patient,
            practitioner_id=payload.practitioner_id,
            start_at=payload.start_at,
            source=source,
            booked_by_user_id=user_id,
            urgency=payload.urgency,
            reason=payload.reason,
            assessment_id=payload.assessment_id,
        )
    except SchedulingError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _commit_and_notify(db, appointment)


@router.get("/mine", response_model=list[AppointmentRead], dependencies=[Depends(require_roles(Role.PATIENT))])
def my_appointments(db: DbSession, user_id: CurrentUserId) -> list[AppointmentRead]:
    patient = patient_service.patient_for_user(db, user_id)
    if patient is None:
        return []
    rows = db.scalars(
        select(Appointment).where(Appointment.patient_id == patient.id).order_by(Appointment.start_at.desc())
    ).all()
    return present_appointments(db, rows)


@router.get("/{appointment_id}", response_model=AppointmentRead)
def read(appointment_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return _present_one(db, _visible_appointment(db, appointment_id, principal, user_id))


@router.post("/{appointment_id}/cancel", response_model=AppointmentRead)
def cancel(
    appointment_id: UUID,
    payload: AppointmentCancel,
    db: DbSession,
    principal: CurrentPrincipal,
    user_id: CurrentUserId,
):
    appointment = _visible_appointment(db, appointment_id, principal, user_id)
    if not _is_staff(principal) and as_utc(appointment.start_at) <= utc_now():
        raise HTTPException(status.HTTP_409_CONFLICT, "Past appointments cannot be cancelled online")
    return _apply(db, appointment, "cancel", payload.reason)


def _apply(
    db: DbSession, appointment: Appointment, action: str, reason: str | None = None, user_id: UUID | None = None
) -> AppointmentRead:
    try:
        transition(appointment, action, reason=reason)
        if action == "start":
            clinical.open_for_appointment(db, appointment)
        elif action == "complete" and user_id is not None:
            finished = clinical.finish_for_appointment(db, appointment, user_id)
            if finished is not None and finished.finished_at is not None:
                # Counted here, in the transaction that closes the visit: a presentation that was
                # seen is exactly what surveillance counts, so the count lands if the visit does.
                # What is written carries no patient, no address and no date of birth — see
                # app/services/surveillance.py.
                surveillance.store(
                    db, surveillance.count_encounter(db, finished, on=local_date(as_utc(finished.finished_at)))
                )
    except (SchedulingError, clinical.ClinicalError) as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _commit_and_notify(db, appointment)


def _front_desk_appointment(db: DbSession, appointment_id: UUID, principal: Principal) -> Appointment:
    if not principal.has_any_role(*FRONT_DESK_ROLES):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this action")
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found")
    return appointment


def _assigned_doctor_appointment(
    db: DbSession, appointment_id: UUID, principal: Principal, user_id: UUID
) -> Appointment:
    if not principal.has_any_role(Role.DOCTOR):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the assigned doctor can do this")
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found")
    practitioner = practitioner_for_user(db, user_id)
    if practitioner is None or practitioner.id != appointment.practitioner_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the assigned doctor can do this")
    return appointment


@router.post("/{appointment_id}/check-in", response_model=AppointmentRead)
def check_in(appointment_id: UUID, db: DbSession, principal: CurrentPrincipal):
    return _apply(db, _front_desk_appointment(db, appointment_id, principal), "check_in")


@router.post("/{appointment_id}/no-show", response_model=AppointmentRead)
def no_show(appointment_id: UUID, db: DbSession, principal: CurrentPrincipal):
    return _apply(db, _front_desk_appointment(db, appointment_id, principal), "no_show")


@router.post("/{appointment_id}/start", response_model=AppointmentRead)
def start(appointment_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return _apply(db, _assigned_doctor_appointment(db, appointment_id, principal, user_id), "start", user_id=user_id)


@router.post("/{appointment_id}/complete", response_model=AppointmentRead)
def complete(appointment_id: UUID, db: DbSession, principal: CurrentPrincipal, user_id: CurrentUserId):
    return _apply(db, _assigned_doctor_appointment(db, appointment_id, principal, user_id), "complete", user_id=user_id)

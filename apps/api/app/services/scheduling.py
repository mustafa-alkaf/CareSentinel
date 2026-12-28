"""Bookable slots, appointment booking and the appointment lifecycle.

Weekly schedules are expressed in the clinic's local time zone; every stored timestamp is
UTC. A practitioner cannot be double-booked: availability is checked here and enforced by a
partial unique index in the database, which also settles races between two bookings.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import as_utc, utc_now
from app.models.clinic import (
    ACTIVE_APPOINTMENT_STATUSES,
    Appointment,
    AppointmentSource,
    AppointmentStatus,
    AppointmentUrgency,
    Practitioner,
    PractitionerSchedule,
)
from app.models.identity import PatientProfile


class SchedulingError(ValueError):
    """A booking or status change that the rules do not allow (HTTP 409)."""


class AppointmentNotFoundError(LookupError):
    pass


@dataclass(frozen=True, order=True)
class Slot:
    start_at: datetime
    end_at: datetime


def local_day_bounds(day: date) -> tuple[datetime, datetime]:
    zone = get_settings().clinic_zone
    start = datetime.combine(day, datetime.min.time(), tzinfo=zone)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def local_date(moment: datetime) -> date:
    return as_utc(moment).astimezone(get_settings().clinic_zone).date()


def available_slots(db: Session, practitioner_id: uuid.UUID, day: date, now: datetime | None = None) -> list[Slot]:
    zone = get_settings().clinic_zone
    schedules = db.scalars(
        select(PractitionerSchedule).where(
            PractitionerSchedule.practitioner_id == practitioner_id,
            PractitionerSchedule.weekday == day.weekday(),
        )
    ).all()
    candidates: set[Slot] = set()
    for block in schedules:
        step = timedelta(minutes=block.slot_minutes)
        cursor = datetime.combine(day, block.start_time, tzinfo=zone)
        end = datetime.combine(day, block.end_time, tzinfo=zone)
        while cursor + step <= end:
            candidates.add(Slot(cursor.astimezone(UTC), (cursor + step).astimezone(UTC)))
            cursor += step
    start_utc, end_utc = local_day_bounds(day)
    taken = {
        as_utc(value)
        for value in db.scalars(
            select(Appointment.start_at).where(
                Appointment.practitioner_id == practitioner_id,
                Appointment.start_at >= start_utc,
                Appointment.start_at < end_utc,
                Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            )
        ).all()
    }
    cutoff = now or utc_now()
    return sorted(slot for slot in candidates if slot.start_at > cutoff and slot.start_at not in taken)


def book_appointment(
    db: Session,
    *,
    patient: PatientProfile,
    practitioner_id: uuid.UUID,
    start_at: datetime,
    source: AppointmentSource,
    booked_by_user_id: uuid.UUID | None,
    urgency: AppointmentUrgency = AppointmentUrgency.ROUTINE,
    reason: str | None = None,
    assessment_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> Appointment:
    now = now or utc_now()
    start_at = as_utc(start_at)
    practitioner = db.get(Practitioner, practitioner_id)
    if practitioner is None or not practitioner.is_active:
        raise SchedulingError("This practitioner is not available for booking")
    if not patient.is_active:
        raise SchedulingError("This patient record is inactive")
    if start_at > now + timedelta(days=get_settings().BOOKING_HORIZON_DAYS):
        raise SchedulingError("Appointments can only be booked up to the booking horizon")
    slot = next(
        (s for s in available_slots(db, practitioner_id, local_date(start_at), now) if s.start_at == start_at), None
    )
    if slot is None:
        raise SchedulingError("This time is not available. Please choose another slot.")
    clash = db.scalar(
        select(Appointment.id).where(
            Appointment.patient_id == patient.id,
            Appointment.start_at == start_at,
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
        )
    )
    if clash is not None:
        raise SchedulingError("The patient already has an appointment at this time")
    appointment = Appointment(
        patient_id=patient.id,
        practitioner_id=practitioner_id,
        start_at=slot.start_at,
        end_at=slot.end_at,
        status=AppointmentStatus.BOOKED,
        source=source,
        urgency=urgency,
        reason=reason,
        assessment_id=assessment_id,
        booked_by_user_id=booked_by_user_id,
    )
    try:
        with db.begin_nested():
            db.add(appointment)
            db.flush()
    except IntegrityError as exc:  # another booking took the slot a moment earlier
        raise SchedulingError("This time was just booked by someone else. Please choose another slot.") from exc
    return appointment


TRANSITIONS: dict[str, tuple[frozenset[AppointmentStatus], AppointmentStatus]] = {
    "check_in": (frozenset({AppointmentStatus.BOOKED}), AppointmentStatus.CHECKED_IN),
    "start": (frozenset({AppointmentStatus.CHECKED_IN}), AppointmentStatus.IN_CONSULTATION),
    "complete": (frozenset({AppointmentStatus.IN_CONSULTATION}), AppointmentStatus.COMPLETED),
    "cancel": (frozenset({AppointmentStatus.BOOKED, AppointmentStatus.CHECKED_IN}), AppointmentStatus.CANCELLED),
    "no_show": (frozenset({AppointmentStatus.BOOKED}), AppointmentStatus.NO_SHOW),
}


def transition(
    appointment: Appointment, action: str, *, now: datetime | None = None, reason: str | None = None
) -> Appointment:
    """Move an appointment through its lifecycle, enforcing the allowed order and timing."""
    now = now or utc_now()
    allowed, target = TRANSITIONS[action]
    if appointment.status not in allowed:
        raise SchedulingError(f"Cannot {action.replace('_', ' ')} an appointment that is {appointment.status.value}")
    start_at = as_utc(appointment.start_at)
    if action == "check_in" and local_date(now) != local_date(start_at):
        raise SchedulingError("Patients can only be checked in on the day of their appointment")
    if action == "no_show" and now < start_at:
        raise SchedulingError("An appointment can only be marked as a no-show after its start time")
    appointment.status = target
    if action == "check_in":
        appointment.checked_in_at = now
    elif action == "start":
        appointment.consultation_started_at = now
    elif action == "complete":
        appointment.completed_at = now
    elif action == "cancel":
        appointment.cancelled_at = now
        appointment.cancellation_reason = reason
    return appointment


# Order of the waiting-room board: who is with a doctor, then the waiting line, then expected arrivals.
_QUEUE_ORDER = {
    AppointmentStatus.IN_CONSULTATION: 0,
    AppointmentStatus.CHECKED_IN: 1,
    AppointmentStatus.BOOKED: 2,
    AppointmentStatus.COMPLETED: 3,
    AppointmentStatus.NO_SHOW: 4,
}


def queue_for_day(db: Session, day: date, practitioner_id: uuid.UUID | None = None) -> list[Appointment]:
    start_utc, end_utc = local_day_bounds(day)
    query = select(Appointment).where(
        Appointment.start_at >= start_utc,
        Appointment.start_at < end_utc,
        Appointment.status != AppointmentStatus.CANCELLED,
    )
    if practitioner_id is not None:
        query = query.where(Appointment.practitioner_id == practitioner_id)
    rows = list(db.scalars(query).all())

    def key(item: Appointment) -> tuple:
        urgent_first = 0 if item.urgency == AppointmentUrgency.URGENT else 1
        if item.status == AppointmentStatus.CHECKED_IN:
            return (_QUEUE_ORDER[item.status], urgent_first, as_utc(item.checked_in_at or item.start_at))
        return (_QUEUE_ORDER[item.status], 0, as_utc(item.start_at))

    return sorted(rows, key=key)

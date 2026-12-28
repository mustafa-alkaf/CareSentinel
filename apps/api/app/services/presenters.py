"""Build appointment responses with patient, practitioner and department names in few queries."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc, utc_now
from app.models.clinic import Appointment, AppointmentStatus, Department, Practitioner
from app.models.clinical import Encounter
from app.models.identity import PatientProfile
from app.schemas.clinic import AppointmentRead, PersonName, QueueEntry
from app.services.clinical import latest_vitals_by_appointment
from app.services.directory import display_name


def _optional_utc(value: datetime | None) -> datetime | None:
    return as_utc(value) if value else None


def present_appointments(db: Session, appointments: Sequence[Appointment]) -> list[AppointmentRead]:
    if not appointments:
        return []
    patients = {
        p.id: p
        for p in db.scalars(select(PatientProfile).where(PatientProfile.id.in_({a.patient_id for a in appointments})))
    }
    practitioners = {
        p.id: p
        for p in db.scalars(select(Practitioner).where(Practitioner.id.in_({a.practitioner_id for a in appointments})))
    }
    departments = {
        d.id: d
        for d in db.scalars(
            select(Department).where(Department.id.in_({p.department_id for p in practitioners.values()}))
        )
    }
    encounters = {
        e.appointment_id: e.id
        for e in db.scalars(select(Encounter).where(Encounter.appointment_id.in_({a.id for a in appointments})))
    }
    result = []
    for a in appointments:
        patient = patients[a.patient_id]
        practitioner = practitioners[a.practitioner_id]
        result.append(
            AppointmentRead(
                id=a.id,
                patient=PersonName(id=patient.id, name=f"{patient.given_name} {patient.family_name}"),
                medical_record_number=patient.medical_record_number,
                practitioner=PersonName(id=practitioner.id, name=display_name(practitioner)),
                department=departments[practitioner.department_id].name,
                start_at=as_utc(a.start_at),
                end_at=as_utc(a.end_at),
                status=a.status,
                source=a.source,
                urgency=a.urgency,
                reason=a.reason,
                checked_in_at=_optional_utc(a.checked_in_at),
                consultation_started_at=_optional_utc(a.consultation_started_at),
                completed_at=_optional_utc(a.completed_at),
                cancelled_at=_optional_utc(a.cancelled_at),
                cancellation_reason=a.cancellation_reason,
                encounter_id=encounters.get(a.id),
            )
        )
    return result


def present_queue(db: Session, appointments: Sequence[Appointment], now: datetime | None = None) -> list[QueueEntry]:
    now = now or utc_now()
    vitals = latest_vitals_by_appointment(db, {a.id for a in appointments})
    entries = []
    position = 0
    for item, base in zip(appointments, present_appointments(db, appointments), strict=True):
        waiting = None
        place = None
        if item.status == AppointmentStatus.CHECKED_IN and item.checked_in_at:
            position += 1
            place = position
            waiting = max(0, int((now - as_utc(item.checked_in_at)).total_seconds() // 60))
        latest = vitals.get(item.id)
        entries.append(
            QueueEntry(
                **base.model_dump(),
                position=place,
                waiting_minutes=waiting,
                news2_score=latest.news2_score if latest else None,
                news2_risk=latest.news2_risk if latest else None,
                vitals_recorded_at=as_utc(latest.recorded_at) if latest else None,
            )
        )
    return entries

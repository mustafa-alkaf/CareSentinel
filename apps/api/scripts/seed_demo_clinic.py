"""Seed a demonstration clinic: departments, practitioners, schedules, patients and today's queue.

Idempotent: existing records (matched by code, email or MRN) are left alone, and today's demo
appointments are created only if the demo doctor has none today. Every person is fictional.
Practitioner and patient emails match the Keycloak demo users, so logins link automatically.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import utc_now
from app.db.session import SessionLocal
from app.models.clinic import (
    Appointment,
    AppointmentSource,
    AppointmentStatus,
    AppointmentUrgency,
    Department,
    Practitioner,
    PractitionerRole,
    PractitionerSchedule,
)
from app.models.identity import PatientProfile
from app.services.scheduling import local_date

DEMO_DOMAIN = "caresentinel.local"

DEPARTMENTS = [
    ("GEN", "General Medicine", "Primary care for adults: first point of contact for most symptoms."),
    ("PED", "Paediatrics", "Care for infants, children and adolescents."),
    ("DERM", "Dermatology", "Skin, hair and nail conditions."),
    ("CARD", "Cardiology", "Heart and circulation."),
]

# (department code, role, title, given, family, specialty, email local part, bookable)
PRACTITIONERS = [
    ("GEN", PractitionerRole.DOCTOR, "Dr", "Daniel", "Okafor", "Family medicine", "doctor.demo", True),
    ("GEN", PractitionerRole.NURSE, None, "Priya", "Nair", "Practice nursing", "nurse.demo", False),
    ("PED", PractitionerRole.DOCTOR, "Dr", "Grace", "Lee", "Paediatrics", "grace.lee", True),
    ("DERM", PractitionerRole.DOCTOR, "Dr", "Ana", "Costa", "Dermatology", "ana.costa", True),
    ("CARD", PractitionerRole.DOCTOR, "Dr", "Samuel", "Mensah", "Cardiology", "samuel.mensah", True),
]

# Morning and afternoon clinics, Monday to Friday.
WEEKLY_BLOCKS = [(time(9, 0), time(12, 0)), (time(13, 0), time(17, 0))]
SLOT_MINUTES = 30


@dataclass(frozen=True)
class DemoPatient:
    mrn: str
    given: str
    family: str
    birth: date
    sex: str
    email: str | None = None
    city: str = "Leeds"


PATIENTS = [
    # Linked to the patient.demo login on first sign-in.
    DemoPatient("CS-DEMO-0001", "Aisha", "Rahman", date(1991, 4, 2), "female", f"patient.demo@{DEMO_DOMAIN}"),
    DemoPatient("CS-DEMO-0002", "Tomás", "García", date(1984, 9, 14), "male"),
    DemoPatient("CS-DEMO-0003", "Mei", "Watanabe", date(2015, 2, 27), "female"),
    DemoPatient("CS-DEMO-0004", "Kwame", "Asante", date(1958, 11, 3), "male"),
    DemoPatient("CS-DEMO-0005", "Fatima", "Zahra", date(1999, 6, 21), "female"),
    DemoPatient("CS-DEMO-0006", "Oliver", "Bennett", date(1972, 1, 9), "male"),
    DemoPatient("CS-DEMO-0007", "Sofia", "Rossi", date(1988, 3, 30), "female"),
    DemoPatient("CS-DEMO-0008", "Arjun", "Mehta", date(2008, 7, 18), "male"),
    DemoPatient("CS-DEMO-0009", "Hannah", "Schmidt", date(1965, 12, 5), "female"),
    DemoPatient("CS-DEMO-0010", "Yusuf", "Demir", date(1979, 5, 11), "male"),
    DemoPatient("CS-DEMO-0011", "Chloe", "Martin", date(1995, 10, 2), "female"),
    DemoPatient("CS-DEMO-0012", "Ibrahim", "Bello", date(1947, 8, 24), "male"),
]

# Today's board for the demo doctor: (slot index in the morning clinic, patient MRN, status, urgency, reason)
TODAY = [
    (0, "CS-DEMO-0004", AppointmentStatus.COMPLETED, AppointmentUrgency.ROUTINE, "Blood pressure review"),
    (1, "CS-DEMO-0002", AppointmentStatus.IN_CONSULTATION, AppointmentUrgency.ROUTINE, "Persistent cough"),
    (2, "CS-DEMO-0005", AppointmentStatus.CHECKED_IN, AppointmentUrgency.URGENT, "Fever and rash for three days"),
    (3, "CS-DEMO-0006", AppointmentStatus.CHECKED_IN, AppointmentUrgency.ROUTINE, "Lower back pain"),
    (4, "CS-DEMO-0007", AppointmentStatus.BOOKED, AppointmentUrgency.ROUTINE, "Medication review"),
    (5, "CS-DEMO-0009", AppointmentStatus.BOOKED, AppointmentUrgency.ROUTINE, "Headaches"),
]


def seed(session: Session, today: date | None = None) -> dict[str, int]:
    counts = {"departments": 0, "practitioners": 0, "schedules": 0, "patients": 0, "appointments": 0}
    departments = {d.code: d for d in session.scalars(select(Department))}
    for code, name, description in DEPARTMENTS:
        if code not in departments:
            departments[code] = Department(code=code, name=name, description=description, is_active=True)
            session.add(departments[code])
            counts["departments"] += 1
    session.flush()

    practitioners = {p.email: p for p in session.scalars(select(Practitioner))}
    for code, role, title, given, family, specialty, local, bookable in PRACTITIONERS:
        email = f"{local}@{DEMO_DOMAIN}"
        if email in practitioners:
            continue
        practitioner = Practitioner(
            department_id=departments[code].id,
            role=role,
            title=title,
            given_name=given,
            family_name=family,
            specialty=specialty,
            email=email,
            is_active=True,
        )
        session.add(practitioner)
        session.flush()
        practitioners[email] = practitioner
        counts["practitioners"] += 1
        if bookable:
            for weekday in range(5):
                for start, end in WEEKLY_BLOCKS:
                    session.add(
                        PractitionerSchedule(
                            practitioner_id=practitioner.id,
                            weekday=weekday,
                            start_time=start,
                            end_time=end,
                            slot_minutes=SLOT_MINUTES,
                        )
                    )
                    counts["schedules"] += 1

    patients = {p.medical_record_number: p for p in session.scalars(select(PatientProfile))}
    for demo in PATIENTS:
        if demo.mrn in patients:
            continue
        patients[demo.mrn] = PatientProfile(
            medical_record_number=demo.mrn,
            given_name=demo.given,
            family_name=demo.family,
            date_of_birth=demo.birth,
            sex_at_birth=demo.sex,
            email=demo.email,
            city=demo.city,
            country="United Kingdom",
            is_active=True,
        )
        session.add(patients[demo.mrn])
        counts["patients"] += 1
    session.flush()

    counts["appointments"] = _seed_today(session, practitioners[f"doctor.demo@{DEMO_DOMAIN}"], patients, today)
    return counts


def _seed_today(session: Session, doctor: Practitioner, patients: dict[str, PatientProfile], today: date | None) -> int:
    zone = get_settings().clinic_zone
    now = utc_now()
    today = today or local_date(now)
    if today.weekday() >= 5:
        return 0  # the clinic is closed at weekends
    day_start = datetime.combine(today, time(0, 0), tzinfo=zone)
    existing = session.scalar(
        select(Appointment.id).where(
            Appointment.practitioner_id == doctor.id,
            Appointment.start_at >= day_start,
            Appointment.start_at < day_start + timedelta(days=1),
        )
    )
    if existing is not None:
        return 0
    morning = datetime.combine(today, WEEKLY_BLOCKS[0][0], tzinfo=zone)
    created = 0
    for index, mrn, status, urgency, reason in TODAY:
        start = morning + timedelta(minutes=SLOT_MINUTES * index)
        arrived = start - timedelta(minutes=15)
        appointment = Appointment(
            patient_id=patients[mrn].id,
            practitioner_id=doctor.id,
            start_at=start,
            end_at=start + timedelta(minutes=SLOT_MINUTES),
            status=status,
            source=AppointmentSource.RECEPTION,
            urgency=urgency,
            reason=reason,
        )
        if status in (AppointmentStatus.CHECKED_IN, AppointmentStatus.IN_CONSULTATION, AppointmentStatus.COMPLETED):
            appointment.checked_in_at = min(arrived, now)
        if status in (AppointmentStatus.IN_CONSULTATION, AppointmentStatus.COMPLETED):
            appointment.consultation_started_at = min(start, now)
        if status == AppointmentStatus.COMPLETED:
            appointment.completed_at = min(start + timedelta(minutes=SLOT_MINUTES), now)
        session.add(appointment)
        created += 1
    return created


def main() -> None:
    with SessionLocal() as session:
        try:
            counts = seed(session)
            session.commit()
        except Exception:
            session.rollback()
            raise
    print("Demo clinic: " + ", ".join(f"{name}={count}" for name, count in counts.items()))


if __name__ == "__main__":
    main()

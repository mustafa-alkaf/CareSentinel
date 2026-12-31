"""Shared clinic fixtures: a fixed clock, a two-doctor clinic, staff tokens and a checked-in visit.

Registered as a pytest plugin in conftest.py, so every test module can use the fixtures.
"""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.models.clinic import Department, Practitioner, PractitionerRole, PractitionerSchedule
from app.models.clinical import Icd10Code
from tests.conftest import bearer

API = "/api/v1"
MONDAY = date(2030, 1, 7)
TUESDAY = MONDAY + timedelta(days=1)
DOCTOR_SUB = "kc-doctor"  # make_token derives the email kc-doctor@example.com


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(datetime(2030, 1, 7, 8, 0, tzinfo=UTC))
    for module in (
        "app.services.scheduling",
        "app.services.presenters",
        "app.api.routes.appointments",
        "app.api.routes.queue",
        "app.services.clinical",
        "app.services.clinical_access",
        "app.services.prescribing",
    ):
        monkeypatch.setattr(f"{module}.utc_now", clock)
    return clock


@pytest.fixture
def clinic(db_session):
    department = Department(code="GEN", name="General Medicine", is_active=True)
    db_session.add(department)
    db_session.flush()
    doctor = Practitioner(
        department_id=department.id,
        role=PractitionerRole.DOCTOR,
        given_name="Daniel",
        family_name="Okafor",
        title="Dr",
        email=f"{DOCTOR_SUB}@example.com",
        is_active=True,
    )
    other = Practitioner(
        department_id=department.id,
        role=PractitionerRole.DOCTOR,
        given_name="Grace",
        family_name="Lee",
        title="Dr",
        email="grace.lee@example.com",
        is_active=True,
    )
    db_session.add_all([doctor, other])
    db_session.flush()
    for practitioner in (doctor, other):
        for weekday in range(5):
            db_session.add(
                PractitionerSchedule(
                    practitioner_id=practitioner.id,
                    weekday=weekday,
                    start_time=time(9, 0),
                    end_time=time(12, 0),
                    slot_minutes=30,
                )
            )
    db_session.commit()
    return {"department": department, "doctor": doctor, "other": other}


@pytest.fixture
def staff(make_token):
    return {
        "reception": bearer(make_token(roles=["receptionist"], subject="kc-reception")),
        "doctor": bearer(make_token(roles=["doctor"], subject=DOCTOR_SUB)),
        "other_doctor": bearer(make_token(roles=["doctor"], subject="kc-grace", email="grace.lee@example.com")),
        "admin": bearer(make_token(roles=["clinic_admin"], subject="kc-admin")),
    }


def register(client, headers, **overrides):
    payload = {"given_name": "Aisha", "family_name": "Rahman", "date_of_birth": "1990-04-02", **overrides}
    response = client.post("/api/v1/patients", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def at(day: date, hour: int, minute: int = 0) -> str:
    return datetime.combine(day, time(hour, minute), tzinfo=UTC).isoformat()


def book(client, headers, practitioner_id, start_at, **extra):
    return client.post(
        "/api/v1/appointments",
        json={"practitioner_id": str(practitioner_id), "start_at": start_at, **extra},
        headers=headers,
    )


@pytest.fixture
def icd10(db_session):
    db_session.add_all(
        [
            Icd10Code(code="I10", billable=True, short_description="Essential hypertension",
                      long_description="Essential (primary) hypertension", release="2027", is_common=True),
            Icd10Code(code="J06.9", billable=True, short_description="Acute URI",
                      long_description="Acute upper respiratory infection, unspecified", release="2027"),
            Icd10Code(code="J45", billable=False, short_description="Asthma",
                      long_description="Asthma", release="2027"),
            Icd10Code(code="J45.909", billable=True, short_description="Unspecified asthma",
                      long_description="Unspecified asthma, uncomplicated", release="2027", is_common=True),
            Icd10Code(code="Z82.5", billable=True, short_description="Family history of asthma",
                      long_description="Family history of asthma and other chronic lower respiratory diseases",
                      release="2027"),
            Icd10Code(code="E11.9", billable=True, short_description="Type 2 diabetes",
                      long_description="Type 2 diabetes mellitus without complications", release="2027"),
        ]
    )  # fmt: skip
    db_session.commit()


@pytest.fixture
def nurse(db_session, clinic, make_token):
    db_session.add(
        Practitioner(
            department_id=clinic["department"].id,
            role=PractitionerRole.NURSE,
            given_name="Priya",
            family_name="Nair",
            email="kc-nurse@example.com",
            is_active=True,
        )
    )
    db_session.commit()
    return bearer(make_token(roles=["nurse"], subject="kc-nurse"))


@pytest.fixture
def visit(client, clinic, staff, clock, icd10):
    """A patient booked with the doctor at 09:00 on Monday, checked in at 08:00."""
    patient = register(client, staff["reception"], date_of_birth="1980-03-01")
    appointment = book(
        client, staff["reception"], clinic["doctor"].id, at(MONDAY, 9), patient_id=patient["id"], reason="Cough"
    ).json()
    assert (
        client.post(f"{API}/appointments/{appointment['id']}/check-in", headers=staff["reception"]).status_code == 200
    )
    return {"patient": patient, "appointment": appointment}


def start(client, staff, visit):
    response = client.post(f"{API}/appointments/{visit['appointment']['id']}/start", headers=staff["doctor"])
    assert response.status_code == 200, response.text
    assert response.json()["encounter_id"]
    return response.json()["encounter_id"]

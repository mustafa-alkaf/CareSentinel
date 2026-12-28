"""Shared clinic fixtures: a fixed clock, a two-doctor clinic and staff tokens.

Registered as a pytest plugin in conftest.py, so every test module can use the fixtures.
"""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.models.clinic import Department, Practitioner, PractitionerRole, PractitionerSchedule
from tests.conftest import bearer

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

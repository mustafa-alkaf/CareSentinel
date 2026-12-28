"""Patients, directory, scheduling, appointment lifecycle and the live queue."""

import re
from datetime import UTC, date, datetime, time, timedelta

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings
from app.models.clinic import Department, Practitioner, PractitionerRole, PractitionerSchedule
from app.models.identity import PatientProfile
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


# --- Patients -------------------------------------------------------------------------


def test_staff_register_and_search_patients(client, staff):
    created = register(client, staff["reception"], email="Aisha@Example.com", phone="+44 20 7946 0000")
    assert re.fullmatch(r"CS-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}", created["medical_record_number"])
    assert created["email"] == "aisha@example.com" and created["has_account"] is False
    register(client, staff["reception"], given_name="Omar", family_name="Haddad")

    by_name = client.get("/api/v1/patients", params={"search": "rahm"}, headers=staff["doctor"]).json()
    assert [p["family_name"] for p in by_name["items"]] == ["Rahman"]
    by_mrn = client.get(
        "/api/v1/patients", params={"search": created["medical_record_number"]}, headers=staff["admin"]
    ).json()
    assert by_mrn["total"] == 1


@pytest.mark.parametrize(
    "overrides",
    [{"date_of_birth": "2999-01-01"}, {"given_name": "   "}, {"sex_at_birth": "robot"}, {"email": "not-an-email"}],
)
def test_patient_registration_is_validated(client, staff, overrides):
    payload = {"given_name": "A", "family_name": "B", **overrides}
    assert client.post("/api/v1/patients", json=payload, headers=staff["reception"]).status_code == 422


def test_patients_cannot_list_or_read_other_patients(client, staff, make_token):
    other = register(client, staff["reception"])
    patient = bearer(make_token(roles=["patient"], subject="kc-p1"))
    assert client.get("/api/v1/patients", headers=patient).status_code == 403
    assert client.get(f"/api/v1/patients/{other['id']}", headers=patient).status_code == 403
    assert client.get("/api/v1/patients").status_code == 401


def test_patient_self_registration(client, make_token):
    patient = bearer(make_token(roles=["patient"], subject="kc-self"))
    assert client.get("/api/v1/patients/me", headers=patient).status_code == 404
    created = client.post("/api/v1/patients/me", json={"given_name": "Lina", "family_name": "Park"}, headers=patient)
    assert created.status_code == 201
    assert created.json()["has_account"] is True and created.json()["email"] == "kc-self@example.com"
    again = client.post("/api/v1/patients/me", json={"given_name": "L", "family_name": "P"}, headers=patient)
    assert again.status_code == 409
    updated = client.put(
        "/api/v1/patients/me", json={"given_name": "Lina", "family_name": "Park", "city": "Leeds"}, headers=patient
    )
    assert updated.json()["city"] == "Leeds"


def test_reception_record_links_to_login_only_with_verified_email(client, staff, make_token):
    record = register(client, staff["reception"], email="kc-linked@example.com")
    unverified = bearer(make_token(roles=["patient"], subject="kc-linked", email_verified=False))
    assert client.get("/api/v1/patients/me", headers=unverified).status_code == 404
    verified = bearer(make_token(roles=["patient"], subject="kc-linked"))
    mine = client.get("/api/v1/patients/me", headers=verified)
    assert mine.status_code == 200
    assert mine.json()["medical_record_number"] == record["medical_record_number"]


def test_practitioner_links_to_staff_login_by_email(client, clinic, staff):
    response = client.get("/api/v1/practitioners/me", headers=staff["doctor"])
    assert response.status_code == 200
    assert response.json()["display_name"] == "Dr Daniel Okafor"


# --- Directory and slots ----------------------------------------------------------------


def test_slots_follow_schedule_and_skip_past_and_booked(client, clinic, staff, clock):
    doctor = clinic["doctor"].id
    tuesday = client.get(f"/api/v1/practitioners/{doctor}/slots", params={"date": TUESDAY}, headers=staff["reception"])
    assert len(tuesday.json()["slots"]) == 6  # 09:00–12:00 in 30-minute slots

    clock.now = datetime(2030, 1, 7, 10, 10, tzinfo=UTC)  # Monday 10:10: earlier slots have passed
    monday = client.get(f"/api/v1/practitioners/{doctor}/slots", params={"date": MONDAY}, headers=staff["reception"])
    assert [s["start_at"][11:16] for s in monday.json()["slots"]] == ["10:30", "11:00", "11:30"]

    patient = register(client, staff["reception"])
    assert book(client, staff["reception"], doctor, at(MONDAY, 11), patient_id=patient["id"]).status_code == 201
    monday = client.get(f"/api/v1/practitioners/{doctor}/slots", params={"date": MONDAY}, headers=staff["reception"])
    assert [s["start_at"][11:16] for s in monday.json()["slots"]] == ["10:30", "11:30"]

    saturday = MONDAY + timedelta(days=5)
    weekend = client.get(f"/api/v1/practitioners/{doctor}/slots", params={"date": saturday}, headers=staff["admin"])
    assert weekend.json()["slots"] == []


def test_slots_respect_clinic_time_zone(client, clinic, staff, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "CLINIC_TIMEZONE", "Asia/Kolkata")  # UTC+05:30
    response = client.get(
        f"/api/v1/practitioners/{clinic['doctor'].id}/slots", params={"date": TUESDAY}, headers=staff["reception"]
    )
    first = datetime.fromisoformat(response.json()["slots"][0]["start_at"])
    assert first == datetime(2030, 1, 8, 3, 30, tzinfo=UTC)  # 09:00 in Kolkata
    assert response.json()["timezone"] == "Asia/Kolkata"


def test_admin_manages_departments_practitioners_and_schedules(client, clinic, staff):
    assert (
        client.post(
            "/api/v1/departments", json={"code": "DERM", "name": "Dermatology"}, headers=staff["doctor"]
        ).status_code
        == 403
    )
    department = client.post(
        "/api/v1/departments", json={"code": "DERM", "name": "Dermatology"}, headers=staff["admin"]
    ).json()
    duplicate = client.post("/api/v1/departments", json={"code": "DERM", "name": "Duplicate"}, headers=staff["admin"])
    assert duplicate.status_code == 409
    practitioner = client.post(
        "/api/v1/practitioners",
        json={
            "department_id": department["id"],
            "role": "doctor",
            "given_name": "Ana",
            "family_name": "Costa",
            "email": "ana.costa@example.com",
        },
        headers=staff["admin"],
    ).json()
    overlapping = [
        {"weekday": 0, "start_time": "09:00", "end_time": "12:00"},
        {"weekday": 0, "start_time": "11:00", "end_time": "13:00"},
    ]
    path = f"/api/v1/practitioners/{practitioner['id']}/schedule"
    assert client.put(path, json=overlapping, headers=staff["admin"]).status_code == 422
    good = [{"weekday": 2, "start_time": "14:00", "end_time": "16:00", "slot_minutes": 20}]
    assert client.put(path, json=good, headers=staff["admin"]).status_code == 200
    assert client.get(path, headers=staff["reception"]).json()[0]["slot_minutes"] == 20
    listed = client.get("/api/v1/practitioners", params={"department_id": department["id"]}, headers=staff["doctor"])
    assert [p["family_name"] for p in listed.json()] == ["Costa"]


# --- Booking ----------------------------------------------------------------------------


def test_no_double_booking_and_only_real_slots(client, clinic, staff, clock):
    doctor = clinic["doctor"].id
    first, second = register(client, staff["reception"]), register(client, staff["reception"], given_name="Omar")
    assert book(client, staff["reception"], doctor, at(TUESDAY, 9), patient_id=first["id"]).status_code == 201
    taken = book(client, staff["reception"], doctor, at(TUESDAY, 9), patient_id=second["id"])
    assert taken.status_code == 409
    off_grid = book(client, staff["reception"], doctor, at(TUESDAY, 9, 10), patient_id=second["id"])
    assert off_grid.status_code == 409
    too_far = book(client, staff["reception"], doctor, at(TUESDAY + timedelta(days=90), 9), patient_id=second["id"])
    assert too_far.status_code == 409
    assert book(client, staff["reception"], doctor, at(TUESDAY, 9)).status_code == 422  # staff must name a patient


def test_cancelled_slot_can_be_rebooked(client, clinic, staff, clock):
    doctor = clinic["doctor"].id
    patient = register(client, staff["reception"])
    booked = book(client, staff["reception"], doctor, at(TUESDAY, 10), patient_id=patient["id"]).json()
    cancelled = client.post(
        f"/api/v1/appointments/{booked['id']}/cancel", json={"reason": "ill"}, headers=staff["reception"]
    )
    assert cancelled.json()["status"] == "cancelled"
    assert book(client, staff["reception"], doctor, at(TUESDAY, 10), patient_id=patient["id"]).status_code == 201


def test_patient_books_views_and_cancels_own_appointments(client, clinic, staff, clock, make_token):
    patient = bearer(make_token(roles=["patient"], subject="kc-pat"))
    doctor = clinic["doctor"].id
    assert book(client, patient, doctor, at(TUESDAY, 9)).status_code == 409  # profile not completed yet
    client.post("/api/v1/patients/me", json={"given_name": "Lina", "family_name": "Park"}, headers=patient)
    mine = book(client, patient, doctor, at(TUESDAY, 9), patient_id="00000000-0000-0000-0000-000000000000")
    assert mine.status_code == 201
    assert mine.json()["patient"]["name"] == "Lina Park"  # a patient cannot book for someone else
    assert mine.json()["source"] == "patient_portal"
    assert [a["id"] for a in client.get("/api/v1/appointments/mine", headers=patient).json()] == [mine.json()["id"]]

    someone_else = register(client, staff["reception"], given_name="Omar")
    theirs = book(client, staff["reception"], doctor, at(TUESDAY, 10), patient_id=someone_else["id"]).json()
    assert client.get(f"/api/v1/appointments/{theirs['id']}", headers=patient).status_code == 404
    assert client.post(f"/api/v1/appointments/{theirs['id']}/cancel", json={}, headers=patient).status_code == 404
    assert client.post(f"/api/v1/appointments/{mine.json()['id']}/cancel", json={}, headers=patient).status_code == 200


def test_patient_upcoming_appointment_limit(client, clinic, staff, clock, make_token):
    patient = bearer(make_token(roles=["patient"], subject="kc-busy"))
    client.post("/api/v1/patients/me", json={"given_name": "Ben", "family_name": "Ng"}, headers=patient)
    for hour, minute in [(9, 0), (9, 30), (10, 0), (10, 30), (11, 0)]:
        assert book(client, patient, clinic["doctor"].id, at(TUESDAY, hour, minute)).status_code == 201
    assert book(client, patient, clinic["doctor"].id, at(TUESDAY, 11, 30)).status_code == 409


def test_patient_cannot_hold_two_appointments_at_once(client, clinic, staff, clock):
    patient = register(client, staff["reception"])
    assert (
        book(client, staff["reception"], clinic["doctor"].id, at(TUESDAY, 9), patient_id=patient["id"]).status_code
        == 201
    )
    clash = book(client, staff["reception"], clinic["other"].id, at(TUESDAY, 9), patient_id=patient["id"])
    assert clash.status_code == 409


# --- Lifecycle --------------------------------------------------------------------------


def test_full_visit_lifecycle_and_permissions(client, clinic, staff, clock):
    patient = register(client, staff["reception"])
    appointment = book(client, staff["reception"], clinic["doctor"].id, at(MONDAY, 9), patient_id=patient["id"]).json()
    path = f"/api/v1/appointments/{appointment['id']}"

    assert client.post(f"{path}/complete", headers=staff["doctor"]).status_code == 409  # not started
    assert client.post(f"{path}/start", headers=staff["doctor"]).status_code == 409  # not checked in
    assert client.post(f"{path}/check-in", headers=staff["doctor"]).status_code == 403  # doctors don't check in
    assert client.post(f"{path}/check-in", headers=staff["reception"]).json()["status"] == "checked_in"
    assert client.post(f"{path}/start", headers=staff["reception"]).status_code == 403
    assert client.post(f"{path}/start", headers=staff["other_doctor"]).status_code == 403  # not the assigned doctor
    started = client.post(f"{path}/start", headers=staff["doctor"]).json()
    assert started["status"] == "in_consultation" and started["consultation_started_at"]
    done = client.post(f"{path}/complete", headers=staff["doctor"]).json()
    assert done["status"] == "completed"
    assert client.post(f"{path}/cancel", json={}, headers=staff["reception"]).status_code == 409


def test_check_in_only_on_the_day_and_no_show_only_after_start(client, clinic, staff, clock):
    patient = register(client, staff["reception"])
    tomorrow = book(client, staff["reception"], clinic["doctor"].id, at(TUESDAY, 9), patient_id=patient["id"]).json()
    assert client.post(f"/api/v1/appointments/{tomorrow['id']}/check-in", headers=staff["reception"]).status_code == 409
    assert client.post(f"/api/v1/appointments/{tomorrow['id']}/no-show", headers=staff["reception"]).status_code == 409
    clock.now = datetime(2030, 1, 8, 9, 20, tzinfo=UTC)
    marked = client.post(f"/api/v1/appointments/{tomorrow['id']}/no-show", headers=staff["reception"])
    assert marked.json()["status"] == "no_show"


# --- Queue ------------------------------------------------------------------------------


def test_queue_orders_patients_and_counts_waiting_time(client, clinic, staff, clock, make_token):
    doctor = clinic["doctor"].id
    ids = {}
    for name, hour, minute, urgency in [
        ("Early", 9, 0, "routine"),
        ("Urgent", 9, 30, "urgent"),
        ("Later", 10, 0, "routine"),
        ("Busy", 10, 30, "routine"),
    ]:
        patient = register(client, staff["reception"], given_name=name)
        ids[name] = book(
            client, staff["reception"], doctor, at(MONDAY, hour, minute), patient_id=patient["id"], urgency=urgency
        ).json()["id"]
    for name, checked_in in [("Busy", (8, 30)), ("Early", (8, 40)), ("Urgent", (8, 50))]:
        clock.now = datetime(2030, 1, 7, *checked_in, tzinfo=UTC)
        client.post(f"/api/v1/appointments/{ids[name]}/check-in", headers=staff["reception"])
    client.post(f"/api/v1/appointments/{ids['Busy']}/start", headers=staff["doctor"])
    clock.now = datetime(2030, 1, 7, 9, 0, tzinfo=UTC)

    board = client.get("/api/v1/queue", params={"date": MONDAY}, headers=staff["doctor"]).json()["entries"]
    assert [e["patient"]["name"].split()[0] for e in board] == ["Busy", "Urgent", "Early", "Later"]
    assert [(e["position"], e["waiting_minutes"]) for e in board] == [(None, None), (1, 10), (2, 20), (None, None)]

    patient = bearer(make_token(roles=["patient"], subject="kc-curious"))
    assert client.get("/api/v1/queue", headers=patient).status_code == 403


def test_queue_websocket_requires_staff_token(client, make_token):
    with client.websocket_connect("/api/v1/queue/events") as ws:
        ws.send_json({"type": "auth", "token": "garbage"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4401
    with client.websocket_connect("/api/v1/queue/events") as ws:
        ws.send_json({"type": "auth", "token": make_token(roles=["patient"])})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4403


def test_queue_websocket_pushes_changes(client, clinic, staff, clock, make_token, audit_events):
    patient = register(client, staff["reception"])
    appointment = book(client, staff["reception"], clinic["doctor"].id, at(MONDAY, 9), patient_id=patient["id"]).json()
    with client.websocket_connect("/api/v1/queue/events") as ws:
        ws.send_json({"type": "auth", "token": make_token(roles=["nurse"], subject="kc-nurse")})
        assert ws.receive_json() == {"type": "ready"}
        client.post(f"/api/v1/appointments/{appointment['id']}/check-in", headers=staff["reception"])
        assert ws.receive_json() == {"type": "queue.changed", "date": "2030-01-07"}
    assert any(e.event_type == "ws.connect" for e in audit_events)


def test_patient_record_reads_are_audited_with_the_patient_id(client, staff, audit_events):
    patient = register(client, staff["reception"])
    client.get(f"/api/v1/patients/{patient['id']}", headers=staff["doctor"])
    read = [e for e in audit_events if e.action == "GET /api/v1/patients/{patient_id}"][0]
    assert read.details["path_params"] == {"patient_id": patient["id"]}


def test_patient_profile_model_supports_walk_ins(db_session):
    walk_in = PatientProfile(medical_record_number="CS-TEST-0001", given_name="A", family_name="B", is_active=True)
    db_session.add(walk_in)
    db_session.commit()
    assert walk_in.user_id is None

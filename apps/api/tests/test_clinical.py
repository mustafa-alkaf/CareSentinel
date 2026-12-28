"""Visits, vital signs (NEWS2), notes, diagnoses, allergies, timeline and clinical access."""

import gzip
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.api.clinical_support import clinical_errors
from app.models.clinic import Practitioner, PractitionerRole
from app.models.clinical import Consciousness, Icd10Code, News2Risk
from app.models.identity import PatientProfile, User
from app.services import clinical, news2
from scripts.import_icd10 import import_icd10
from tests.clinic_support import MONDAY, at, book, register
from tests.conftest import bearer

API = "/api/v1"
NORMAL_VITALS = {
    "respiratory_rate": 16,
    "spo2": 98,
    "on_supplemental_oxygen": False,
    "systolic_bp": 124,
    "diastolic_bp": 78,
    "heart_rate": 72,
    "consciousness": "alert",
    "temperature_c": 36.8,
}


# --- NEWS2 ----------------------------------------------------------------------------


def vitals(**changes):
    values = {**NORMAL_VITALS, **changes}
    values["consciousness"] = Consciousness(values["consciousness"]) if values["consciousness"] else None
    values.pop("diastolic_bp")
    return news2.News2Input(**values)


def test_news2_normal_observations_score_zero():
    result = news2.calculate(vitals(), age_years=40)
    assert (result.score, result.risk) == (0, News2Risk.LOW)
    assert set(result.parameters) == {
        "respiratory_rate",
        "spo2",
        "supplemental_oxygen",
        "systolic_bp",
        "heart_rate",
        "consciousness",
        "temperature",
    }


@pytest.mark.parametrize(
    ("field", "value", "points"),
    [
        ("respiratory_rate", 8, 3),
        ("respiratory_rate", 9, 1),
        ("respiratory_rate", 11, 1),
        ("respiratory_rate", 12, 0),
        ("respiratory_rate", 20, 0),
        ("respiratory_rate", 21, 2),
        ("respiratory_rate", 24, 2),
        ("respiratory_rate", 25, 3),
        ("spo2", 91, 3),
        ("spo2", 92, 2),
        ("spo2", 93, 2),
        ("spo2", 94, 1),
        ("spo2", 95, 1),
        ("spo2", 96, 0),
        ("systolic_bp", 90, 3),
        ("systolic_bp", 91, 2),
        ("systolic_bp", 100, 2),
        ("systolic_bp", 101, 1),
        ("systolic_bp", 110, 1),
        ("systolic_bp", 111, 0),
        ("systolic_bp", 219, 0),
        ("systolic_bp", 220, 3),
        ("heart_rate", 40, 3),
        ("heart_rate", 41, 1),
        ("heart_rate", 50, 1),
        ("heart_rate", 51, 0),
        ("heart_rate", 90, 0),
        ("heart_rate", 91, 1),
        ("heart_rate", 110, 1),
        ("heart_rate", 111, 2),
        ("heart_rate", 130, 2),
        ("heart_rate", 131, 3),
        ("temperature_c", 35.0, 3),
        ("temperature_c", 35.1, 1),
        ("temperature_c", 36.0, 1),
        ("temperature_c", 36.1, 0),
        ("temperature_c", 38.0, 0),
        ("temperature_c", 38.1, 1),
        ("temperature_c", 39.0, 1),
        ("temperature_c", 39.1, 2),
        ("consciousness", "new_confusion", 3),
        ("consciousness", "unresponsive", 3),
        ("on_supplemental_oxygen", True, 2),
    ],
)
def test_news2_chart_boundaries(field, value, points):
    assert news2.calculate(vitals(**{field: value}), age_years=40).score == points


def test_news2_risk_bands():
    # A single parameter scoring 3 raises a low aggregate to low-medium.
    assert news2.calculate(vitals(respiratory_rate=25), 40).risk == News2Risk.LOW_MEDIUM
    assert news2.calculate(vitals(respiratory_rate=22, heart_rate=95), 40).risk == News2Risk.LOW  # 2 + 1
    medium = news2.calculate(vitals(respiratory_rate=22, heart_rate=115, temperature_c=38.5), 40)  # 2 + 2 + 1
    assert (medium.score, medium.risk) == (5, News2Risk.MEDIUM)
    high = news2.calculate(vitals(respiratory_rate=26, spo2=90, systolic_bp=88), 40)
    assert (high.score, high.risk) == (9, News2Risk.HIGH)


def test_news2_needs_all_parameters_and_an_adult():
    incomplete = news2.calculate(vitals(spo2=None), 40)
    assert incomplete.score is None and "all seven" in (incomplete.note or "")
    child = news2.calculate(vitals(), 12)
    assert child.score is None and "under 16" in (child.note or "")
    assert news2.calculate(vitals(), None).score == 0  # unknown age: still scored


# --- ICD-10-CM ------------------------------------------------------------------------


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


def test_icd10_import_is_idempotent_and_validates_common_codes(db_session, tmp_path):
    source = tmp_path / "codes.csv.gz"
    with gzip.open(source, "wt", encoding="utf-8") as handle:
        handle.write("code,billable,short_description,long_description\n")
        handle.write("A09,1,Gastroenteritis,Infectious gastroenteritis and colitis\n")
        handle.write("J45,0,Asthma,Asthma\n")
    common = tmp_path / "common.txt"
    common.write_text("# comment\nA09\n")
    first = import_icd10(db_session, source, "2027", common)
    second = import_icd10(db_session, source, "2027", common)
    assert (first.inserted, second.inserted, second.updated) == (2, 0, 0)
    assert db_session.get(Icd10Code, "A09").is_common
    common.write_text("J45\n")
    with pytest.raises(ValueError, match="not billable"):
        import_icd10(db_session, source, "2027", common)


def test_icd10_search_ranks_common_codes_and_hides_headings(client, icd10, staff):
    def search(q, **params):
        response = client.get(f"{API}/terminology/icd10", params={"q": q, **params}, headers=staff["doctor"])
        assert response.status_code == 200, response.text
        return [item["code"] for item in response.json()]

    assert search("asthma") == ["J45.909", "Z82.5"]
    assert search("J45") == ["J45.909"]
    assert sorted(search("J45", billable_only="false")) == ["J45", "J45.909"]
    assert search("upper respiratory") == ["J06.9"]
    assert client.get(f"{API}/terminology/icd10", params={"q": "asthma"}, headers=staff["reception"]).status_code == 403


# --- A full visit ---------------------------------------------------------------------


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


def test_triage_vitals_score_news2_and_show_on_the_queue(client, visit, nurse, staff, clock):
    patient_id = visit["patient"]["id"]
    payload = {**NORMAL_VITALS, "appointment_id": visit["appointment"]["id"], "respiratory_rate": 26, "spo2": 93}
    response = client.post(f"{API}/patients/{patient_id}/vitals", json=payload, headers=nurse)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["news2_score"], body["news2_risk"]) == (5, "medium")  # 3 + 2
    assert body["recorded_by"]
    queue = client.get(f"{API}/queue", params={"date": MONDAY.isoformat()}, headers=staff["doctor"]).json()
    entry = next(e for e in queue["entries"] if e["id"] == visit["appointment"]["id"])
    assert (entry["news2_score"], entry["news2_risk"]) == (5, "medium")

    encounter_id = start(client, staff, visit)
    encounter = client.get(f"{API}/encounters/{encounter_id}", headers=staff["doctor"]).json()
    assert [v["news2_score"] for v in encounter["vitals"]] == [5]  # triage vitals joined the visit
    assert encounter["chief_complaint"] == "Cough"
    assert encounter["patient"]["medical_record_number"] == visit["patient"]["medical_record_number"]


def test_vitals_validation(client, visit, nurse):
    url = f"{API}/patients/{visit['patient']['id']}/vitals"
    assert client.post(url, json={}, headers=nurse).status_code == 422
    assert client.post(url, json={"systolic_bp": 120}, headers=nurse).status_code == 422
    assert client.post(url, json={"systolic_bp": 80, "diastolic_bp": 90}, headers=nurse).status_code == 422
    assert client.post(url, json={"spo2": 101}, headers=nurse).status_code == 422
    partial = client.post(url, json={"heart_rate": 80, "weight_kg": 80, "height_cm": 180}, headers=nurse).json()
    assert partial["news2_score"] is None and partial["bmi"] == 24.7


def test_notes_are_drafts_until_signed_then_need_addenda(client, visit, staff, make_token):
    encounter_id = start(client, staff, visit)
    notes = f"{API}/encounters/{encounter_id}/notes"
    draft = client.post(notes, json={"subjective": "Dry cough for 3 days"}, headers=staff["doctor"])
    assert draft.status_code == 201, draft.text
    note_id = draft.json()["id"]
    assert client.post(notes, json={"plan": "x"}, headers=staff["doctor"]).status_code == 409  # one draft each

    # The visit cannot be completed while the doctor's own draft is unsigned.
    complete = client.post(f"{API}/appointments/{visit['appointment']['id']}/complete", headers=staff["doctor"])
    assert complete.status_code == 409 and "draft" in complete.json()["detail"]

    updated = client.put(
        f"{notes}/{note_id}",
        json={"subjective": "Dry cough for 3 days", "assessment": "Viral URTI", "plan": "Fluids, review if worse"},
        headers=staff["doctor"],
    )
    assert updated.status_code == 200 and updated.json()["assessment"] == "Viral URTI"
    signed = client.post(f"{notes}/{note_id}/sign", headers=staff["doctor"]).json()
    assert signed["status"] == "signed" and signed["signed_at"]
    assert client.put(f"{notes}/{note_id}", json={"plan": "changed"}, headers=staff["doctor"]).status_code == 409
    assert client.delete(f"{notes}/{note_id}", headers=staff["doctor"]).status_code == 409

    addendum = client.post(f"{notes}/{note_id}/addenda", json={"body": "Patient also reports sore throat"},
                           headers=staff["doctor"])  # fmt: skip
    assert addendum.status_code == 201 and addendum.json()["amends_note_id"] == note_id
    assert addendum.json()["status"] == "signed"

    complete = client.post(f"{API}/appointments/{visit['appointment']['id']}/complete", headers=staff["doctor"])
    assert complete.status_code == 200
    encounter = client.get(f"{API}/encounters/{encounter_id}", headers=staff["doctor"]).json()
    assert encounter["status"] == "finished" and encounter["finished_at"]
    assert client.post(notes, json={"plan": "late"}, headers=staff["doctor"]).status_code == 409


def test_empty_drafts_cannot_be_signed_and_drafts_stay_private(client, visit, staff, nurse):
    encounter_id = start(client, staff, visit)
    notes = f"{API}/encounters/{encounter_id}/notes"
    note_id = client.post(notes, json={"subjective": "  "}, headers=staff["doctor"]).json()["id"]
    assert client.post(f"{notes}/{note_id}/sign", headers=staff["doctor"]).status_code == 409
    # Another clinician neither sees nor edits someone else's draft.
    assert client.get(f"{API}/encounters/{encounter_id}", headers=nurse).json()["notes"] == []
    assert client.put(f"{notes}/{note_id}", json={"plan": "x"}, headers=nurse).status_code == 403
    assert client.delete(f"{notes}/{note_id}", headers=staff["doctor"]).status_code == 204


def test_diagnoses_problem_list_and_resolution(client, visit, staff):
    encounter_id = start(client, staff, visit)
    url = f"{API}/encounters/{encounter_id}/diagnoses"
    primary = client.post(url, json={"code": "j06.9", "rank": "primary"}, headers=staff["doctor"])
    assert primary.status_code == 201, primary.text
    assert primary.json()["code"] == "J06.9"
    assert primary.json()["description"] == "Acute upper respiratory infection, unspecified"
    second_primary = client.post(url, json={"code": "I10", "rank": "primary"}, headers=staff["doctor"])
    assert second_primary.status_code == 409 and "primary" in second_primary.json()["detail"]
    chronic = client.post(url, json={"code": "I10", "is_chronic": True}, headers=staff["doctor"])
    assert chronic.status_code == 201
    assert client.post(url, json={"code": "I10"}, headers=staff["doctor"]).status_code == 409  # duplicate
    assert client.post(url, json={"code": "J45"}, headers=staff["doctor"]).status_code == 409  # heading
    assert client.post(url, json={"code": "XYZ"}, headers=staff["doctor"]).status_code == 409

    assert client.post(f"{API}/appointments/{visit['appointment']['id']}/complete",
                       headers=staff["doctor"]).status_code == 200  # fmt: skip
    summary = client.get(f"{API}/patients/{visit['patient']['id']}/clinical-summary", headers=staff["doctor"]).json()
    # The acute diagnosis resolved with the visit; the chronic one stays on the problem list.
    assert [p["code"] for p in summary["problems"]] == ["I10"]
    assert summary["recent_encounters"][0]["primary_diagnosis"].startswith("J06.9")
    assert client.post(url, json={"code": "E11.9"}, headers=staff["doctor"]).status_code == 409  # visit finished

    diagnosis = f"{API}/patients/{visit['patient']['id']}/diagnoses/{chronic.json()['id']}"
    resolved = client.patch(diagnosis, json={"clinical_status": "resolved"}, headers=staff["doctor"])
    assert resolved.status_code == 200 and resolved.json()["resolved_on"] == MONDAY.isoformat()
    error = client.patch(diagnosis, json={"clinical_status": "entered_in_error"}, headers=staff["doctor"])
    assert error.status_code == 200
    assert client.patch(diagnosis, json={"clinical_status": "active"}, headers=staff["doctor"]).status_code == 409


def test_a_visit_keeps_one_primary_diagnosis_when_ranks_change(client, visit, staff):
    encounter_id = start(client, staff, visit)
    url = f"{API}/encounters/{encounter_id}/diagnoses"
    first = client.post(url, json={"code": "J06.9", "rank": "primary"}, headers=staff["doctor"]).json()
    second = client.post(url, json={"code": "I10"}, headers=staff["doctor"]).json()
    patient = f"{API}/patients/{visit['patient']['id']}/diagnoses"

    promoted = client.patch(f"{patient}/{second['id']}", json={"rank": "primary"}, headers=staff["doctor"])
    assert promoted.status_code == 409 and "primary" in promoted.json()["detail"]
    # The refused change left the session usable and the first diagnosis untouched.
    assert client.patch(f"{patient}/{first['id']}", json={"clinical_status": "entered_in_error"},
                        headers=staff["doctor"]).status_code == 200  # fmt: skip
    promoted = client.patch(f"{patient}/{second['id']}", json={"rank": "primary"}, headers=staff["doctor"])
    assert promoted.status_code == 200 and promoted.json()["rank"] == "primary"


def test_a_refused_change_is_rolled_back(db_session, visit):
    patient = db_session.get(PatientProfile, uuid.UUID(visit["patient"]["id"]))
    before = patient.allergies_reviewed_at
    with pytest.raises(HTTPException) as refused, clinical_errors(db_session):
        patient.allergies_reviewed_at = datetime(2030, 1, 7, 9, tzinfo=UTC)
        raise clinical.ClinicalError("refused after a change")
    assert refused.value.status_code == 409
    db_session.flush()
    assert db_session.get(PatientProfile, patient.id).allergies_reviewed_at == before


def test_nurses_cannot_record_diagnoses(client, visit, staff, nurse):
    encounter_id = start(client, staff, visit)
    response = client.post(f"{API}/encounters/{encounter_id}/diagnoses", json={"code": "I10"}, headers=nurse)
    assert response.status_code == 403


def test_allergies_and_review(client, visit, staff):
    base = f"{API}/patients/{visit['patient']['id']}/allergies"
    assert client.get(base, headers=staff["doctor"]).json() == {"reviewed_at": None, "allergies": []}
    reviewed = client.post(f"{base}/reviewed", headers=staff["doctor"]).json()
    assert reviewed["reviewed_at"] and reviewed["allergies"] == []  # "no known allergies"
    created = client.post(
        base,
        json={"substance": "Penicillin", "category": "medication", "drug_class": "penicillin",
              "reaction": "Hives", "severity": "moderate"},
        headers=staff["doctor"],
    )  # fmt: skip
    assert created.status_code == 201, created.text
    duplicate = client.post(base, json={"substance": "penicillin", "category": "medication"}, headers=staff["doctor"])
    assert duplicate.status_code == 409
    inactive = client.patch(f"{base}/{created.json()['id']}", json={"status": "inactive"}, headers=staff["doctor"])
    assert inactive.json()["status"] == "inactive"
    assert client.get(base, headers=staff["doctor"]).json()["allergies"] == []


# --- Access to the clinical record ----------------------------------------------------


def test_only_treating_clinicians_open_the_record(client, visit, staff, nurse, clock):
    patient_id = visit["patient"]["id"]
    summary = f"{API}/patients/{patient_id}/clinical-summary"
    assert client.get(summary, headers=staff["doctor"]).status_code == 200  # has an appointment with the patient
    assert client.get(summary, headers=nurse).status_code == 200  # the patient is at the clinic today
    denied = client.get(summary, headers=staff["other_doctor"])
    assert denied.status_code == 403 and denied.headers["X-Emergency-Access"] == "available"
    for role in ("reception", "admin"):
        response = client.get(summary, headers=staff[role])
        assert response.status_code == 403 and "X-Emergency-Access" not in response.headers
    # Demographics stay visible to front-desk staff.
    assert client.get(f"{API}/patients/{patient_id}", headers=staff["reception"]).status_code == 200

    # Tomorrow the nurse no longer has a reason to see the record.
    clock.now += timedelta(days=1)
    assert client.get(summary, headers=nurse).status_code == 403
    assert client.get(summary, headers=staff["doctor"]).status_code == 200


def test_break_the_glass_is_time_limited_and_reviewable(client, visit, staff, clock):
    patient_id = visit["patient"]["id"]
    summary = f"{API}/patients/{patient_id}/clinical-summary"
    access = client.get(f"{API}/patients/{patient_id}/access", headers=staff["other_doctor"]).json()
    assert access == {"basis": None, "can_request_emergency": True, "emergency_expires_at": None}

    url = f"{API}/patients/{patient_id}/emergency-access"
    assert client.post(url, json={"reason": "too short"}, headers=staff["other_doctor"]).status_code == 422
    assert client.post(url, json={"reason": "Covering for Dr Okafor"}, headers=staff["reception"]).status_code == 403
    grant = client.post(url, json={"reason": "Covering for Dr Okafor today"}, headers=staff["other_doctor"])
    assert grant.status_code == 201, grant.text
    assert client.get(summary, headers=staff["other_doctor"]).status_code == 200
    access = client.get(f"{API}/patients/{patient_id}/access", headers=staff["other_doctor"]).json()
    assert access["basis"] == "emergency" and access["emergency_expires_at"]

    review = client.get(f"{API}/audit/emergency-access", headers=staff["admin"])
    assert review.status_code == 200
    assert [(g["reason"], g["medical_record_number"]) for g in review.json()] == [
        ("Covering for Dr Okafor today", visit["patient"]["medical_record_number"])
    ]
    assert client.get(f"{API}/audit/emergency-access", headers=staff["doctor"]).status_code == 403

    clock.now += timedelta(hours=4, minutes=1)
    assert client.get(summary, headers=staff["other_doctor"]).status_code == 403


def test_patients_read_their_own_record_without_drafts(client, visit, staff, make_token, db_session):
    encounter_id = start(client, staff, visit)
    notes = f"{API}/encounters/{encounter_id}/notes"
    signed_id = client.post(notes, json={"assessment": "Viral URTI"}, headers=staff["doctor"]).json()["id"]
    client.post(f"{notes}/{signed_id}/sign", headers=staff["doctor"])
    client.post(f"{API}/encounters/{encounter_id}/diagnoses", json={"code": "J06.9", "rank": "primary"},
                headers=staff["doctor"])  # fmt: skip

    patient = bearer(make_token(roles=["patient"], subject="kc-aisha", email="aisha@example.com"))
    profile = db_session.get(PatientProfile, uuid.UUID(visit["patient"]["id"]))
    client.get(f"{API}/me", headers=patient)  # provisions the user
    profile.user_id = db_session.query(User).filter_by(external_subject="kc-aisha").one().id
    db_session.commit()

    timeline = client.get(f"{API}/patients/me/timeline", headers=patient)
    assert timeline.status_code == 200, timeline.text
    kinds = [event["kind"] for event in timeline.json()["events"]]
    assert {"encounter", "note", "diagnosis"} <= set(kinds)
    # Starting a second (draft) note must not leak into the patient's view.
    client.post(f"{API}/encounters/{encounter_id}/notes", json={"plan": "secret draft"}, headers=staff["doctor"])
    details = [event["detail"] for event in client.get(f"{API}/patients/me/timeline", headers=patient).json()["events"]]
    assert "secret draft" not in details
    summary = client.get(f"{API}/patients/me/clinical-summary", headers=patient).json()
    assert [p["code"] for p in summary["problems"]] == ["J06.9"]
    # Patients cannot use staff endpoints, even for their own record.
    assert client.get(f"{API}/patients/{visit['patient']['id']}/timeline", headers=patient).status_code == 403
    assert client.get(f"{API}/encounters/{encounter_id}", headers=patient).status_code == 403


def test_clinical_reads_are_audited_with_the_patient(client, visit, staff, audit_events):
    client.get(f"{API}/patients/{visit['patient']['id']}/timeline", headers=staff["doctor"])
    event = next(e for e in reversed(audit_events) if e.action.endswith("/timeline"))
    assert event.details["path_params"]["patient_id"] == visit["patient"]["id"]

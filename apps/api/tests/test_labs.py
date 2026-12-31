"""The laboratory catalogue, ordering, result flagging, the review step and what patients see."""

import uuid

import pytest

from app.models.identity import PatientProfile, User
from app.models.labs import ResultFlag
from app.services.lab_catalogue import LabCatalogueError, get_catalogue, parse_catalogue
from tests.clinic_support import API, start
from tests.conftest import bearer

# --- The catalogue --------------------------------------------------------------------


def test_the_shipped_catalogue_is_valid():
    catalogue = get_catalogue()
    assert catalogue.version and len(catalogue.panels) >= 8
    for panel in catalogue.panels.values():
        assert panel.analytes and panel.specimen
        for analyte in panel.analytes:
            assert analyte.ranges and analyte.name


def test_catalogue_validation_reports_every_problem():
    document = {
        "version": "test",
        "panels": [
            {"code": "fbc", "name": "FBC", "analytes": [
                {"code": "hb", "name": "Haemoglobin", "unit": "g/L",
                 "ranges": [{"low": 130, "high": 170, "sex": "male"}], "critical_low": 140},
                {"code": "wcc", "name": "White cells", "unit": "10⁹/L", "ranges": [{}]},
                {"code": "mcv", "name": "MCV", "unit": "fL", "ranges": [{"low": 100, "high": 80}]},
            ]},
            {"code": "empty", "name": "Nothing", "analytes": []},
        ],
    }  # fmt: skip
    with pytest.raises(LabCatalogueError) as error:
        parse_catalogue(document)
    message = str(error.value)
    for problem in (
        "sex-specific ranges need a fallback",
        "critical low 140 is not below the reference range",
        "analyte fbc.wcc: a reference range needs a low or a high value",
        "reference range 100–80 is not ascending",
        "panel empty: needs at least one analyte",
    ):
        assert problem in message


@pytest.mark.parametrize(
    ("value", "sex", "expected"),
    [
        (140, "male", ResultFlag.NORMAL),
        (140, "female", ResultFlag.NORMAL),
        (125, "male", ResultFlag.LOW),
        (125, "female", ResultFlag.NORMAL),  # the female reference range starts at 120
        (115, "female", ResultFlag.LOW),
        (118, None, ResultFlag.LOW),  # fallback range when sex is not recorded
        (70, "male", ResultFlag.CRITICAL_LOW),
        (210, "female", ResultFlag.CRITICAL_HIGH),
    ],
)
def test_haemoglobin_is_flagged_against_the_right_reference_range(value, sex, expected):
    haemoglobin = get_catalogue().panel("fbc").analyte("haemoglobin")
    flag, reference = haemoglobin.flag(value, sex, 40)
    assert flag == expected
    assert reference.describe(0) == {"male": "130–170", "female": "120–150", None: "120–170"}[sex]


def test_open_ended_ranges_read_sensibly():
    egfr = get_catalogue().panel("u-and-e").analyte("egfr")
    assert egfr.range_for(None, None).describe(0) == "≥ 60"
    assert egfr.flag(45, None, None)[0] == ResultFlag.LOW
    assert egfr.flag(90, None, None)[0] == ResultFlag.NORMAL
    cholesterol = get_catalogue().panel("lipids").analyte("total-cholesterol")
    assert cholesterol.range_for(None, None).describe(1) == "≤ 5.0"


def test_lab_panel_search_for_clinicians(client, staff):
    def search(q):
        response = client.get(f"{API}/terminology/lab-panels", params={"q": q}, headers=staff["doctor"])
        assert response.status_code == 200, response.text
        return [p["code"] for p in response.json()]

    assert search("urea") == ["u-and-e"]
    assert search("potassium") == ["u-and-e"]  # found through its analytes
    assert "hba1c" in search("hba")
    assert client.get(f"{API}/terminology/lab-panels", headers=staff["reception"]).status_code == 403


# --- Ordering and results -------------------------------------------------------------


@pytest.fixture
def lab(client, staff, visit, nurse):
    encounter_id = start(client, staff, visit)
    patient_id = visit["patient"]["id"]

    class Helpers:
        encounter = encounter_id
        patient = patient_id

        @staticmethod
        def order(panel_code="u-and-e", **extra):
            return client.post(
                f"{API}/encounters/{encounter_id}/lab-orders",
                json={"panel_code": panel_code, **extra},
                headers=staff["doctor"],
            )

        @staticmethod
        def results(order_id, results, headers=None):
            return client.post(
                f"{API}/lab-orders/{order_id}/results", json={"results": results}, headers=headers or nurse
            )

    return Helpers


NORMAL_UE = [
    {"analyte_code": "sodium", "value": 140},
    {"analyte_code": "potassium", "value": 4.2},
    {"analyte_code": "urea", "value": 5.0},
    {"analyte_code": "creatinine", "value": 80},
    {"analyte_code": "egfr", "value": 88},
]


def flags(order):
    return {r["analyte_code"]: r["flag"] for r in order["results"]}


def test_a_lab_request_runs_from_order_to_review(client, staff, lab, nurse):
    ordered = lab.order(priority="urgent", clinical_details="Vomiting, on ramipril")
    assert ordered.status_code == 201, ordered.text
    body = ordered.json()
    assert (body["panel_name"], body["status"], body["priority"]) == ("Urea and electrolytes", "ordered", "urgent")
    assert body["specimen"] == "Blood (serum)" and body["ordered_by"]
    assert lab.order().status_code == 409  # already requested in this visit

    order_id = body["id"]
    collected = client.post(f"{API}/lab-orders/{order_id}/collected", headers=nurse)
    assert collected.status_code == 200 and collected.json()["status"] == "collected"

    recorded = lab.results(order_id, [*NORMAL_UE[:1], {"analyte_code": "potassium", "value": 6.9}, *NORMAL_UE[2:]])
    assert recorded.status_code == 201, recorded.text
    resulted = recorded.json()
    assert resulted["status"] == "resulted" and resulted["has_critical_result"]
    assert flags(resulted)["potassium"] == "critical_high"
    assert flags(resulted)["sodium"] == "normal"
    # The worst results come first, and each keeps the range it was judged against.
    assert resulted["results"][0]["analyte_code"] == "potassium"
    assert resulted["results"][0]["reference_text"] == "3.5–5.3"
    assert resulted["results"][0]["recorded_by"]
    assert lab.results(order_id, NORMAL_UE).status_code == 409  # results already recorded

    waiting = client.get(f"{API}/lab-orders/worklist", headers=staff["doctor"]).json()
    assert [entry["order"]["id"] for entry in waiting] == [order_id]
    assert waiting[0]["medical_record_number"] == visit_mrn(client, staff, lab.patient)

    reviewed = client.post(
        f"{API}/lab-orders/{order_id}/review", json={"comment": "Repeat urgently"}, headers=staff["doctor"]
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["reviewed_by"] and reviewed.json()["review_comment"] == "Repeat urgently"
    assert client.post(f"{API}/lab-orders/{order_id}/review", json={}, headers=staff["doctor"]).status_code == 409
    assert client.get(f"{API}/lab-orders/worklist", headers=staff["doctor"]).json() == []


def visit_mrn(client, staff, patient_id):
    return client.get(f"{API}/patients/{patient_id}", headers=staff["doctor"]).json()["medical_record_number"]


def test_results_are_checked_against_the_catalogue(client, staff, lab, nurse):
    order_id = lab.order("fbc").json()["id"]
    assert lab.results(order_id, [{"analyte_code": "sodium", "value": 140}]).status_code == 409  # wrong panel
    assert lab.results(order_id, [{"analyte_code": "haemoglobin"}]).status_code == 422  # no value
    twice = [{"analyte_code": "platelets", "value": 300}, {"analyte_code": "platelets", "value": 310}]
    assert lab.results(order_id, twice).status_code == 409
    assert lab.order("not-a-panel").status_code == 409

    # A comment instead of a number is allowed, and is never flagged.
    recorded = lab.results(order_id, [{"analyte_code": "haemoglobin", "text_value": "Sample haemolysed"}])
    assert recorded.status_code == 201
    result = recorded.json()["results"][0]
    assert (result["text_value"], result["value"], result["flag"]) == ("Sample haemolysed", None, "normal")


def test_nurses_cannot_order_review_or_cancel(client, staff, lab, nurse):
    order_id = lab.order().json()["id"]
    assert client.post(f"{API}/encounters/{lab.encounter}/lab-orders",
                       json={"panel_code": "fbc"}, headers=nurse).status_code == 403  # fmt: skip
    assert client.post(f"{API}/lab-orders/{order_id}/review", json={}, headers=nurse).status_code == 403
    assert client.post(f"{API}/lab-orders/{order_id}/cancel", json={"reason": "No longer needed"},
                       headers=nurse).status_code == 403  # fmt: skip
    assert client.get(f"{API}/lab-orders/worklist", headers=nurse).status_code == 403
    assert client.get(f"{API}/patients/{lab.patient}/lab-orders", headers=staff["reception"]).status_code == 403


def test_a_cancelled_request_leaves_the_record_but_keeps_its_reason(client, staff, lab):
    order_id = lab.order("crp").json()["id"]
    cancelled = client.post(
        f"{API}/lab-orders/{order_id}/cancel", json={"reason": "Patient declined the blood test"},
        headers=staff["doctor"],
    )  # fmt: skip
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_reason"] == "Patient declined the blood test"
    assert lab.results(order_id, [{"analyte_code": "crp", "value": 3}]).status_code == 409
    assert lab.order("crp").status_code == 201  # the panel can be requested again

    events = client.get(f"{API}/patients/{lab.patient}/timeline", headers=staff["doctor"]).json()["events"]
    assert sum(1 for e in events if e["kind"] == "lab") == 1  # the cancelled one is gone


def test_a_result_can_be_marked_as_entered_in_error(client, staff, lab, nurse):
    order_id = lab.order("crp").json()["id"]
    recorded = lab.results(order_id, [{"analyte_code": "crp", "value": 140}])
    result_id = recorded.json()["results"][0]["id"]
    corrected = client.delete(f"{API}/lab-orders/{order_id}/results/{result_id}", headers=nurse)
    assert corrected.status_code == 200 and corrected.json()["results"] == []
    assert client.delete(f"{API}/lab-orders/{order_id}/results/{result_id}", headers=nurse).status_code == 409
    assert client.delete(f"{API}/lab-orders/{order_id}/results/{uuid.uuid4()}", headers=nurse).status_code == 404


def test_requests_need_an_open_visit(client, staff, lab, visit):
    assert client.post(f"{API}/appointments/{visit['appointment']['id']}/complete",
                       headers=staff["doctor"]).status_code == 200  # fmt: skip
    finished = lab.order("crp")
    assert finished.status_code == 409 and "finished" in finished.json()["detail"]


def test_patients_see_results_only_after_a_doctor_has_reviewed_them(client, staff, lab, db_session, make_token):
    order_id = lab.order("hba1c").json()["id"]
    lab.results(order_id, [{"analyte_code": "hba1c", "value": 58}])
    patient = bearer(make_token(roles=["patient"], subject="kc-lab-patient", email="lab-patient@example.com"))
    client.get(f"{API}/me", headers=patient)  # provisions the user
    profile = db_session.get(PatientProfile, uuid.UUID(lab.patient))
    profile.user_id = db_session.query(User).filter_by(external_subject="kc-lab-patient").one().id
    db_session.commit()

    def patient_view():
        summary = client.get(f"{API}/patients/me/clinical-summary", headers=patient).json()
        timeline = client.get(f"{API}/patients/me/timeline", headers=patient).json()
        return summary["lab_orders"], [e for e in timeline["events"] if e["kind"] == "lab"]

    assert patient_view() == ([], [])
    # The clinic sees the result, and the timeline says it is still waiting.
    clinic = client.get(f"{API}/patients/{lab.patient}/clinical-summary", headers=staff["doctor"]).json()
    assert [o["panel_code"] for o in clinic["lab_orders"]] == ["hba1c"]
    assert clinic["lab_orders"][0]["results"][0]["flag"] == "high"
    clinic_events = client.get(f"{API}/patients/{lab.patient}/timeline", headers=staff["doctor"]).json()["events"]
    assert [e["status"] for e in clinic_events if e["kind"] == "lab"] == ["awaiting review"]

    client.post(f"{API}/lab-orders/{order_id}/review", json={"comment": "Diabetes: book a review"},
                headers=staff["doctor"])  # fmt: skip
    orders, events = patient_view()
    assert [o["panel_name"] for o in orders] == ["HbA1c"]
    assert orders[0]["review_comment"] == "Diabetes: book a review"
    assert [(e["title"], e["status"]) for e in events] == [("HbA1c results", "reviewed")]
    assert "HbA1c high" in events[0]["detail"]

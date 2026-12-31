"""The formulary and prescribing with allergy, interaction, duplicate and caution checks."""

import uuid
from datetime import timedelta

import pytest

from app.models.identity import PatientProfile, User
from app.models.medication import AlertSeverity
from app.services.formulary import FormularyError, get_formulary, parse_formulary
from tests.clinic_support import API, MONDAY, start
from tests.conftest import bearer

# --- The formulary --------------------------------------------------------------------


def test_the_shipped_formulary_is_valid_and_internally_consistent():
    formulary = get_formulary()
    assert formulary.version and len(formulary.drugs) >= 60 and len(formulary.rules) >= 30
    for drug in formulary.drugs.values():
        assert drug.products and drug.classes
    for rule in formulary.rules:
        assert rule.effect.endswith(".") and rule.advice.endswith(".")
    assert {r.severity for r in formulary.rules} == set(AlertSeverity)


def test_formulary_validation_reports_every_problem():
    document = {
        "version": "test",
        "classes": [{"code": "nsaid", "name": "NSAIDs", "cross_reactive": ["salicylate"]}],
        "drugs": [
            {"code": "ibuprofen", "name": "Ibuprofen", "classes": ["nsaid", "analgesic"], "products": []},
            {"code": "brufen", "name": "Brufen", "synonyms": ["ibuprofen"], "classes": ["nsaid"],
             "products": [{"strength": "200 mg", "form": "tablet", "route": "oral"}]},
        ],
        "interactions": [{"id": "x", "a": ["drug:ibuprofen"], "b": ["class:opioid"], "severity": "severe",
                          "effect": "Bleeding.", "advice": "Avoid."}],
    }  # fmt: skip
    with pytest.raises(FormularyError) as error:
        parse_formulary(document)
    message = str(error.value)
    for problem in (
        "cross-reacts with unknown class salicylate",
        "unknown class analgesic",
        "needs at least one product",
        "name 'ibuprofen' is also used by ibuprofen",
        "unknown selector class:opioid",
        "unknown severity 'severe'",
    ):
        assert problem in message


def test_allergy_text_is_mapped_to_a_drug_or_class():
    formulary = get_formulary()
    assert formulary.resolve_substance("Penicillin") == (None, "penicillin")
    assert formulary.resolve_substance(" codeine ") == ("codeine", None)
    assert formulary.resolve_substance("NSAIDs") == (None, "nsaid")
    assert formulary.resolve_substance("Acetaminophen") == ("paracetamol", None)
    assert formulary.resolve_substance("Sulfa drugs") == (None, None)


def test_interaction_rules_apply_in_either_order_but_not_to_the_same_drug():
    formulary = get_formulary()
    rule = next(r for r in formulary.rules if r.id == "anticoagulant-nsaid")
    warfarin, ibuprofen = formulary.drug("warfarin"), formulary.drug("ibuprofen")
    assert rule.applies(warfarin, ibuprofen) and rule.applies(ibuprofen, warfarin)
    assert not rule.applies(ibuprofen, ibuprofen)


def test_drug_search_for_clinicians(client, staff):
    response = client.get(f"{API}/terminology/drugs", params={"q": "acetam"}, headers=staff["doctor"])
    assert response.status_code == 200
    assert [d["code"] for d in response.json()] == ["paracetamol"]
    statins = client.get(f"{API}/terminology/drugs", params={"q": "statin"}, headers=staff["doctor"]).json()
    assert {d["code"] for d in statins} == {"atorvastatin", "simvastatin"}
    assert client.get(f"{API}/terminology/drugs", params={"q": "statin"}, headers=staff["reception"]).status_code == 403


# --- Prescribing ----------------------------------------------------------------------


PRODUCTS = {
    "paracetamol": ("500 mg", "tablet"),
    "amoxicillin": ("500 mg", "capsule"),
    "cefalexin": ("500 mg", "capsule"),
    "codeine": ("30 mg", "tablet"),
    "warfarin": ("3 mg", "tablet"),
    "apixaban": ("5 mg", "tablet"),
    "ibuprofen": ("400 mg", "tablet"),
    "sildenafil": ("50 mg", "tablet"),
    "glyceryl-trinitrate": ("400 micrograms/dose", "sublingual spray"),
}


def draft(drug_code, **changes):
    strength, form = PRODUCTS[drug_code]
    return {"drug_code": drug_code, "strength": strength, "form": form, "dose": "1", "frequency": "twice a day",
            **changes}  # fmt: skip


@pytest.fixture
def rx(client, staff, visit):
    """A visit in progress, with helpers to check, prescribe and record allergies."""
    encounter_id = start(client, staff, visit)
    patient_id = visit["patient"]["id"]

    class Helpers:
        encounter = encounter_id
        patient = patient_id

        @staticmethod
        def check(drug_code, **changes):
            url = f"{API}/encounters/{encounter_id}/prescriptions/check"
            response = client.post(url, json=draft(drug_code, **changes), headers=staff["doctor"])
            assert response.status_code == 200, response.text
            return response.json()

        @staticmethod
        def prescribe(drug_code, **changes):
            url = f"{API}/encounters/{encounter_id}/prescriptions"
            return client.post(url, json=draft(drug_code, **changes), headers=staff["doctor"])

        @staticmethod
        def allergy(substance, severity="moderate", **extra):
            body = {"substance": substance, "category": "medication", "severity": severity, **extra}
            response = client.post(f"{API}/patients/{patient_id}/allergies", json=body, headers=staff["doctor"])
            assert response.status_code == 201, response.text
            return response.json()

    return Helpers


def rules(check):
    return [(a["rule"], a["severity"]) for a in check["alerts"]]


def test_a_safe_prescription_joins_the_visit_summary_and_timeline(client, staff, rx, nurse):
    assert rx.check("paracetamol") == {"formulary_version": get_formulary().version, "blocked": False,
                                       "override_required": False, "alerts": []}  # fmt: skip
    response = rx.prescribe("paracetamol", dose="2 tablets", frequency="four times a day", duration_days=5)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["drug_name"], body["route"], body["status"]) == ("Paracetamol", "oral", "active")
    assert (body["start_on"], body["end_on"]) == (MONDAY.isoformat(), (MONDAY + timedelta(days=4)).isoformat())
    assert body["prescriber_name"]

    visit = client.get(f"{API}/encounters/{rx.encounter}", headers=staff["doctor"]).json()
    assert [p["drug_code"] for p in visit["prescriptions"]] == ["paracetamol"]
    summary = client.get(f"{API}/patients/{rx.patient}/clinical-summary", headers=nurse).json()
    assert [m["drug_code"] for m in summary["medications"]] == ["paracetamol"]
    events = client.get(f"{API}/patients/{rx.patient}/timeline", headers=staff["doctor"]).json()["events"]
    assert any(e["kind"] == "prescription" and e["title"].startswith("Prescribed Paracetamol") for e in events)
    # Nurses read the medication list; only doctors prescribe.
    assert client.get(f"{API}/patients/{rx.patient}/prescriptions", headers=nurse).status_code == 200
    url = f"{API}/encounters/{rx.encounter}/prescriptions"
    assert client.post(url, json=draft("paracetamol"), headers=nurse).status_code == 403
    assert client.post(url, json=draft("paracetamol", strength="1 g"), headers=staff["doctor"]).status_code == 409


def test_allergies_block_warn_or_need_a_reason(rx):
    penicillin = rx.allergy("Penicillin", reaction="Hives")
    assert (penicillin["drug_code"], penicillin["drug_class"]) == (None, "penicillin")

    amoxicillin = rx.check("amoxicillin")
    assert rules(amoxicillin) == [("allergy-same-class", "major")]
    assert amoxicillin["override_required"] and not amoxicillin["blocked"]
    assert "Hives" in amoxicillin["alerts"][0]["message"]
    refused = rx.prescribe("amoxicillin")
    assert refused.status_code == 409 and "reason" in refused.json()["detail"]
    assert rx.prescribe("amoxicillin", override_reason="short").status_code == 409

    accepted = rx.prescribe("amoxicillin", override_reason="Tolerated amoxicillin in 2029 without reaction")
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["override_reason"].startswith("Tolerated")
    assert [(a["rule"], a["overridden"]) for a in accepted.json()["alerts"]] == [("allergy-same-class", True)]

    # Cephalosporins may cross-react: shown for information after a non-severe reaction.
    assert ("allergy-cross-reactive", "moderate") in rules(rx.check("cefalexin"))

    rx.allergy("Codeine", severity="severe", reaction="Anaphylaxis")
    codeine = rx.check("codeine")
    assert codeine["blocked"] and rules(codeine)[0] == ("allergy-same-drug", "contraindicated")
    blocked = rx.prescribe("codeine", override_reason="I am sure this is fine to prescribe")
    assert blocked.status_code == 409 and "contraindicated" in blocked.json()["detail"]


def test_an_unrecognised_medication_allergy_asks_for_a_manual_check(rx):
    rx.allergy("Sulfa drugs")
    assert rules(rx.check("paracetamol")) == [("allergy-unchecked", "moderate")]


def test_allergy_links_are_validated(client, staff, rx):
    url = f"{API}/patients/{rx.patient}/allergies"
    unknown = {"substance": "Something", "category": "medication", "drug_code": "not-a-drug"}
    assert client.post(url, json=unknown, headers=staff["doctor"]).status_code == 409
    food = {"substance": "Peanut", "category": "food", "drug_class": "nsaid"}
    assert client.post(url, json=food, headers=staff["doctor"]).status_code == 409


def test_interactions_duplicates_and_cautions(rx):
    warfarin = rx.check("warfarin")
    assert rules(warfarin) == [("drug-caution", "moderate")]
    assert rx.prescribe("warfarin", frequency="once a day").status_code == 201

    ibuprofen = rx.check("ibuprofen")
    assert rules(ibuprofen) == [("anticoagulant-nsaid", "major")]
    assert "bleeding" in ibuprofen["alerts"][0]["message"]
    assert rules(rx.check("warfarin")) == [("duplicate-drug", "major"), ("drug-caution", "moderate")]
    assert rules(rx.check("apixaban")) == [("duplicate-class", "major")]

    assert rx.prescribe("sildenafil", frequency="when required").status_code == 201
    nitrate = rx.check("glyceryl-trinitrate")
    assert nitrate["blocked"] and rules(nitrate) == [("pde5-nitrate", "contraindicated")]
    assert rx.prescribe("glyceryl-trinitrate", override_reason="Chest pain, needs it now").status_code == 409


def test_stopped_and_finished_prescriptions_no_longer_count(client, staff, rx, clock):
    warfarin = rx.prescribe("warfarin").json()
    url = f"{API}/patients/{rx.patient}/prescriptions/{warfarin['id']}"
    assert client.patch(url, json={"status": "stopped", "reason": "x"}, headers=staff["doctor"]).status_code == 422
    stopped = client.patch(url, json={"status": "stopped", "reason": "INR unstable"}, headers=staff["doctor"])
    assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
    again = client.patch(url, json={"status": "stopped", "reason": "Again please"}, headers=staff["doctor"])
    assert again.status_code == 409
    assert rules(rx.check("ibuprofen")) == []

    rx.prescribe("amoxicillin", duration_days=5)
    mistake = rx.prescribe("paracetamol").json()
    client.patch(f"{API}/patients/{rx.patient}/prescriptions/{mistake['id']}",
                 json={"status": "entered_in_error", "reason": "Wrong patient"}, headers=staff["doctor"])  # fmt: skip
    events = client.get(f"{API}/patients/{rx.patient}/timeline", headers=staff["doctor"]).json()["events"]
    assert not any("Paracetamol" in e["title"] for e in events)

    clock.now += timedelta(days=6)  # the amoxicillin course has finished
    summary = client.get(f"{API}/patients/{rx.patient}/clinical-summary", headers=staff["doctor"]).json()
    assert summary["medications"] == []
    listed = client.get(f"{API}/patients/{rx.patient}/prescriptions", headers=staff["doctor"]).json()
    assert {p["drug_code"]: p["status"] for p in listed} == {
        "amoxicillin": "completed",
        "paracetamol": "entered_in_error",
        "warfarin": "stopped",
    }


def test_prescribing_needs_an_open_visit(client, staff, rx, visit):
    assert client.post(f"{API}/appointments/{visit['appointment']['id']}/complete",
                       headers=staff["doctor"]).status_code == 200  # fmt: skip
    finished = rx.prescribe("paracetamol")
    assert finished.status_code == 409 and "finished" in finished.json()["detail"]


def test_patients_see_their_current_medications(client, staff, rx, make_token, db_session):
    rx.prescribe("paracetamol", dose="2 tablets", frequency="up to four times a day")
    patient = bearer(make_token(roles=["patient"], subject="kc-rx-patient", email="rx-patient@example.com"))
    client.get(f"{API}/me", headers=patient)  # provisions the user
    profile = db_session.get(PatientProfile, uuid.UUID(rx.patient))
    profile.user_id = db_session.query(User).filter_by(external_subject="kc-rx-patient").one().id
    db_session.commit()

    summary = client.get(f"{API}/patients/me/clinical-summary", headers=patient)
    assert summary.status_code == 200, summary.text
    assert [(m["drug_name"], m["dose"]) for m in summary.json()["medications"]] == [("Paracetamol", "2 tablets")]
    assert client.get(f"{API}/patients/{rx.patient}/prescriptions", headers=patient).status_code == 403

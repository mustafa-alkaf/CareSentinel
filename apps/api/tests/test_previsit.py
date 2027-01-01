"""The pre-visit summary: what the model is shown, and what it is allowed to say about it.

A summary is read *instead of* the record, which is what makes a wrong sentence here worse than a
wrong sentence anywhere else in the system. So: the facts carry no identifiers, every reference
resolves to a row the model was given, and a number the cited rows do not contain costs the
summary — it is refused rather than flagged, because there is no paraphrase of a record that
invents a figure.
"""

import json
from dataclasses import dataclass, field

import pytest

from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy, build_gateway
from app.llm.types import Completion, Embedding, Generation, Health, LlmUnavailable, Vectors
from app.services import previsit
from app.services.previsit import Fact, Unusable, facts_for, summarise_before_visit
from tests.clinic_support import API, MONDAY, start


@dataclass(slots=True)
class _Model:
    payload: object = None
    error: Exception | None = None
    calls: list[Generation] = field(default_factory=list)

    @property
    def name(self) -> str:
        return "fake"

    def health(self) -> Health:
        return Health(backend=self.name, reachable=True, models=("fake-model",))

    def generate(self, request: Generation) -> Completion:
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return Completion(text=json.dumps(self.payload), model="fake-model", backend=self.name, duration_ms=1.0)

    def embed(self, request: Embedding) -> Vectors:
        raise NotImplementedError


@pytest.fixture
def backend():
    return _Model()


@pytest.fixture
def gateway(backend):
    return Gateway(
        backend=backend,
        models=ModelPolicy(default="fake-model", embedding="fake-embed", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture
def recorded(client, visit, staff, icd10, db_session):
    """A patient with something in their record: an allergy, a problem, observations and a visit."""
    patient_id = visit["patient"]["id"]
    encounter_id = start(client, staff, visit)
    client.post(
        f"{API}/patients/{patient_id}/allergies",
        json={"substance": "Penicillin", "category": "medication", "reaction": "Rash", "severity": "severe"},
        headers=staff["doctor"],
    )
    vitals = client.post(
        f"{API}/patients/{patient_id}/vitals",
        json={
            "encounter_id": encounter_id,
            "respiratory_rate": 22,
            "spo2": 90,
            "systolic_bp": 104,
            "diastolic_bp": 68,
            "heart_rate": 105,
            "temperature_c": 38.4,
        },
        headers=staff["doctor"],
    )
    assert vitals.status_code == 201, vitals.text
    client.post(
        f"{API}/encounters/{encounter_id}/diagnoses",
        json={"code": "I10", "is_chronic": True},
        headers=staff["doctor"],
    )
    from app.models.identity import PatientProfile

    patient = db_session.get(PatientProfile, __import__("uuid").UUID(patient_id))
    return {"patient": patient, "patient_id": patient_id, "encounter_id": encounter_id}


def _note(summary="Penicillin allergy with a rash. Hypertension on the problem list.", citations=("allergy:",)):
    return {"summary": summary, "citations": list(citations)}


# --- What the model is shown ------------------------------------------------------------------


def test_no_identifier_reaches_the_model(recorded, db_session):
    """Not redaction after the event: a name, a date of birth and a record number are never
    assembled into a fact. The clinician already knows who they are looking at."""
    patient = recorded["patient"]
    facts = facts_for(db_session, patient, today=MONDAY)

    assert facts
    text = " ".join(fact.text for fact in facts)
    assert patient.given_name not in text
    assert patient.family_name not in text
    assert patient.medical_record_number not in text
    assert "1980" not in text, "the date of birth"


def test_every_fact_resolves_to_a_row_of_the_record(recorded, db_session):
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)

    kinds = {fact.kind for fact in facts}
    assert {"allergy", "problem", "vitals"} <= kinds
    assert all(fact.reference.startswith(f"{fact.kind}:") for fact in facts)
    assert all(fact.record_id is not None for fact in facts if fact.kind != "red_flag")


def test_what_would_change_the_first_decision_comes_first(recorded, db_session):
    """A long record is cut from the bottom, so an allergy survives it and a fifth past visit
    does not."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    order = [fact.kind for fact in facts]

    assert order.index("allergy") < order.index("problem")
    assert order.index("problem") < order.index("vitals")


def test_a_firing_rule_is_shown_as_a_fact_in_its_own_right(recorded, db_session):
    """A saturation of 90% fires a rule. The summary should be able to say so and cite the rule."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)

    flags = [fact for fact in facts if fact.kind == "red_flag"]
    assert flags and flags[0].reference.startswith("red_flag:rf-")
    assert [fact.kind for fact in facts][0] == "red_flag", "before anything else"


def test_a_patient_with_nothing_recorded_never_reaches_a_model(client, visit, staff, db_session, gateway, backend):
    from uuid import UUID

    from app.models.identity import PatientProfile

    patient = db_session.get(PatientProfile, UUID(visit["patient"]["id"]))

    summary = summarise_before_visit(db_session, gateway, patient, today=MONDAY)

    assert summary.unusable is Unusable.NOTHING_RECORDED
    assert backend.calls == []
    assert summary.note == ""


# --- What it is allowed to say -----------------------------------------------------------------


def _first(facts, kind):
    return next(fact.reference for fact in facts if fact.kind == kind)


def test_a_checkable_summary_is_returned_with_what_it_cites(recorded, db_session, gateway, backend):
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    allergy = _first(facts, "allergy")
    backend.payload = _note(summary="Allergic to penicillin, with a rash.", citations=[allergy])

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.written_by_model
    assert summary.unusable is None
    assert [fact.reference for fact in summary.citations] == [allergy]
    assert summary.note == "Allergic to penicillin, with a rash."


def test_a_number_the_cited_records_do_not_hold_costs_the_summary(recorded, db_session, gateway, backend):
    """Refused, not flagged. A dose or a result invented in a note a doctor reads in place of the
    chart is the worst failure this system can produce."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _note(summary="Blood pressure was 180 systolic.", citations=[_first(facts, "vitals")])

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.unusable is Unusable.INVENTED_A_NUMBER
    assert summary.invented_numbers == ("180",)
    assert summary.note == ""
    assert any("180" in warning for warning in summary.warnings)


def test_a_number_copied_from_a_cited_record_is_fine(recorded, db_session, gateway, backend):
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _note(
        summary="Observations show a respiratory rate of 22 and a temperature of 38.4.",
        citations=[_first(facts, "vitals")],
    )

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.written_by_model, summary.invented_numbers


def test_a_number_from_a_record_it_did_not_cite_still_costs_it(recorded, db_session, gateway, backend):
    """Citing the allergy and quoting the observations is not grounding: the check is against what
    the summary says it rests on, not against everything the model happened to be shown."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _note(summary="Temperature 38.4.", citations=[_first(facts, "allergy")])

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.unusable is Unusable.INVENTED_A_NUMBER
    assert "38.4" in summary.invented_numbers


def test_an_invented_reference_leaves_nothing_to_check_against(recorded, db_session, gateway, backend):
    backend.payload = _note(citations=["allergy:00000000-0000-0000-0000-000000000000"])

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.unusable is Unusable.UNSUPPORTED
    assert summary.note == ""


def test_counting_numbers_are_not_treated_as_claims(recorded, db_session, gateway, backend):
    """ "Two active problems" does not need a digit in a record to be true of the records shown."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _note(summary="There is 1 recorded allergy.", citations=[_first(facts, "allergy")])

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.written_by_model


def test_a_model_that_cannot_be_reached_still_leaves_the_record(recorded, db_session, gateway, backend):
    backend.error = LlmUnavailable("nothing is listening")

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY)

    assert summary.unusable is Unusable.MODEL_FAILED
    assert summary.record.allergies.allergies, "the record is returned whatever happens to the note"
    assert summary.red_flags is not None


def test_with_no_model_installed_the_record_is_shown_without_a_note(recorded, db_session):
    """The offline answer cites nothing, so the ordinary gate shows the record on its own. A
    template sentence here would be a summary nobody wrote over a record nobody read."""
    summary = summarise_before_visit(db_session, build_gateway(), recorded["patient"], today=MONDAY)

    assert not summary.written_by_model
    assert summary.note == ""
    assert any("No language model is installed" in warning for warning in summary.warnings)


def test_the_facts_are_capped_so_a_long_record_cannot_fill_the_context(recorded, db_session, gateway, backend):
    many = tuple(
        Fact(reference=f"problem:{index}", kind="problem", title=f"Problem {index}", body="Recorded.")
        for index in range(previsit.FACTS_SHOWN * 2)
    )
    backend.payload = _note(summary="Several problems are recorded.", citations=["problem:0"])

    summary = summarise_before_visit(db_session, gateway, recorded["patient"], today=MONDAY, facts=many)

    assert len(summary.shown) == len(many), "the caller's own list is used as given"
    assert len(facts_for(db_session, recorded["patient"], today=MONDAY)) <= previsit.FACTS_SHOWN


# --- Over the API ----------------------------------------------------------------------------


def test_a_doctor_with_a_care_relationship_gets_the_record_and_its_facts(client, recorded, staff):
    body = client.get(f"{API}/patients/{recorded['patient_id']}/pre-visit", headers=staff["doctor"]).json()

    assert body["record"]["allergies"]["allergies"]
    assert body["shown"]
    assert body["red_flags"]["ruleset_version"]
    assert body["written_by_model"] is False, "no model is installed in the tests"
    assert body["unusable"] == "unsupported"


def test_a_doctor_without_one_is_refused(client, recorded, staff):
    response = client.get(f"{API}/patients/{recorded['patient_id']}/pre-visit", headers=staff["other_doctor"])

    assert response.status_code == 403


def test_a_patient_cannot_read_a_pre_visit_summary(client, recorded, make_token):
    from tests.conftest import bearer

    patient = bearer(make_token(roles=["patient"], subject="kc-aisha"))

    assert client.get(f"{API}/patients/{recorded['patient_id']}/pre-visit", headers=patient).status_code == 403


def test_it_needs_a_token(client, recorded):
    assert client.get(f"{API}/patients/{recorded['patient_id']}/pre-visit").status_code == 401

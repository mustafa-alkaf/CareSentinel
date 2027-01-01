"""The scribe: a draft note nobody signed yet, and codes that had to exist.

Two things are being defended. The note becomes the clinical record the moment it is signed, so a
draft stating an observation nobody made is discarded rather than shown to the doctor who would
sign it. And a code goes on a bill, so a suggested code is looked up rather than trusted, and the
description shown is the table's rather than the model's wording of it.
"""

import json
from dataclasses import dataclass, field
from uuid import UUID

import pytest

from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy, build_gateway
from app.llm.types import Completion, Embedding, Generation, Health, LlmUnavailable, Task, Vectors
from app.models.clinical import Encounter
from app.services.scribe import Withheld, draft_note
from tests.clinic_support import API, start

ROUGH = "cough 3/7, no fever, chest clear, prob viral URTI, fluids and review if worse"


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
def encounter(client, visit, staff, icd10, db_session):
    encounter_id = start(client, staff, visit)
    vitals = client.post(
        f"{API}/patients/{visit['patient']['id']}/vitals",
        json={"encounter_id": encounter_id, "temperature_c": 37.1, "heart_rate": 78},
        headers=staff["doctor"],
    )
    assert vitals.status_code == 201, vitals.text
    db_session.commit()
    return db_session.get(Encounter, UUID(encounter_id))


def _draft(
    subjective="Cough for three days. No fever reported.",
    objective="Chest clear on auscultation.",
    assessment="Probable viral upper respiratory tract infection.",
    plan="Fluids and review if worse.",
    codes=("J06.9",),
):
    return {
        "subjective": subjective,
        "objective": objective,
        "assessment": assessment,
        "plan": plan,
        "codes": list(codes),
    }


# --- The note ---------------------------------------------------------------------------------


def test_rough_notes_become_a_draft_in_four_sections(encounter, db_session, gateway, backend):
    backend.payload = _draft()

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert drafted.withheld is None
    assert drafted.written_by_model
    assert drafted.subjective.startswith("Cough for three days")
    assert drafted.plan == "Fluids and review if worse."
    assert drafted.notes == ROUGH, "the draft is shown beside what it was written from"


def test_an_observation_nobody_made_is_discarded_not_shown(encounter, db_session, gateway, backend):
    """The doctor would be the one signing it. A blood pressure that appears in neither the notes
    nor the chart was added by the model."""
    backend.payload = _draft(objective="Chest clear. Blood pressure 180/100.")

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert drafted.withheld is Withheld.INVENTED_A_NUMBER
    assert set(drafted.invented_numbers) >= {"180", "100"}
    assert drafted.objective == ""
    assert any("180" in warning for warning in drafted.warnings)


def test_an_observation_already_recorded_this_visit_is_allowed(encounter, db_session, gateway, backend):
    """The source is everything the doctor wrote *plus* everything the visit measured."""
    backend.payload = _draft(objective="Temperature 37.1°C, heart rate 78. Chest clear.")

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert drafted.written_by_model, drafted.invented_numbers
    assert "37.1" in drafted.observations


def test_the_doctors_own_shorthand_is_a_source_for_its_numbers(encounter, db_session, gateway, backend):
    backend.payload = _draft(subjective="Cough for 3 days.")

    drafted = draft_note(db_session, gateway, encounter, "cough 3/7")

    assert drafted.written_by_model


def test_an_empty_draft_is_reported_rather_than_shown_as_a_note(encounter, db_session, gateway, backend):
    backend.payload = _draft(subjective="", objective="", assessment="", plan="", codes=())

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert drafted.withheld is Withheld.NOTHING_WRITTEN
    assert drafted.empty


def test_nothing_typed_never_reaches_a_model(encounter, db_session, gateway, backend):
    drafted = draft_note(db_session, gateway, encounter, "   ")

    assert drafted.withheld is Withheld.NOTHING_TO_ORGANISE
    assert backend.calls == []


def test_a_model_that_cannot_be_reached_hands_the_notes_back(encounter, db_session, gateway, backend):
    backend.error = LlmUnavailable("nothing is listening")

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert drafted.withheld is Withheld.MODEL_FAILED
    assert drafted.subjective == ROUGH, "the doctor keeps what they typed"


def test_with_no_model_installed_the_notes_come_back_unchanged(encounter, db_session):
    """Verbatim on purpose: a word-matcher cannot tell a finding from a symptom, and guessing the
    section would move a finding into a heading a doctor then signs."""
    drafted = draft_note(db_session, build_gateway(), encounter, ROUGH)

    assert not drafted.written_by_model
    assert drafted.subjective == ROUGH
    assert drafted.objective == drafted.assessment == drafted.plan == ""
    assert any("returned unchanged" in warning for warning in drafted.warnings)


def test_a_pasted_document_cannot_become_the_prompt(encounter, db_session, gateway, backend):
    backend.payload = _draft(subjective="Cough.", objective="", assessment="", plan="", codes=())

    drafted = draft_note(db_session, gateway, encounter, "cough " * 4000)

    assert len(drafted.notes) <= 6000
    given = [call for call in backend.calls if call.task is Task.SCRIBE_NOTE][0].messages[-1].content
    assert len(given.split("ROUGH NOTES: ")[1]) <= 6100


# --- The codes --------------------------------------------------------------------------------


def test_a_suggested_code_is_shown_as_the_table_has_it(encounter, db_session, gateway, backend):
    """The model's wording of what a code means is a guess; the table is the authority."""
    backend.payload = _draft(codes=["J06.9"])

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert [code.code for code in drafted.codes] == ["J06.9"]
    assert drafted.codes[0].description == "Acute upper respiratory infection, unspecified"
    assert drafted.codes[0].billable


def test_a_code_that_does_not_exist_is_dropped_and_named(encounter, db_session, gateway, backend):
    backend.payload = _draft(codes=["Z99.999", "J06.9"])

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert [code.code for code in drafted.codes] == ["J06.9"]
    assert "Z99.999" in drafted.rejected_codes
    assert any("not billable" in warning for warning in drafted.warnings)


def test_a_category_heading_is_not_a_diagnosis(encounter, db_session, gateway, backend):
    """The same rule the diagnosis endpoint enforces, applied before the doctor sees the choice."""
    backend.payload = _draft(codes=["J45"])

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert drafted.codes == ()
    assert "J45" in drafted.rejected_codes


def test_a_code_is_tidied_before_it_is_looked_up(encounter, db_session, gateway, backend):
    backend.payload = _draft(codes=["  j06.9  "])

    drafted = draft_note(db_session, gateway, encounter, ROUGH)

    assert [code.code for code in drafted.codes] == ["J06.9"]


def test_the_codes_are_capped_and_kept_in_the_models_own_order(encounter, db_session, gateway, backend):
    backend.payload = _draft(codes=["J06.9", "I10", "J06.9", "E11.9"])

    drafted = draft_note(db_session, gateway, encounter, ROUGH, codes=2)

    assert [code.code for code in drafted.codes] == ["J06.9", "I10"]
    assert [code.rank for code in drafted.codes] == [1, 2]


# --- Over the API -----------------------------------------------------------------------------


def test_a_doctor_on_the_visit_can_draft_and_nothing_is_saved(client, visit, staff, icd10, db_session):
    encounter_id = start(client, staff, visit)

    response = client.post(f"{API}/encounters/{encounter_id}/scribe", json={"notes": ROUGH}, headers=staff["doctor"])

    assert response.status_code == 200
    body = response.json()
    assert body["notes"] == ROUGH
    assert any("Nothing is saved" in warning for warning in body["warnings"])
    # The record is untouched: the draft is not a note until the doctor writes one.
    assert client.get(f"{API}/encounters/{encounter_id}", headers=staff["doctor"]).json()["notes"] == []


def test_a_nurse_cannot_draft_a_note_for_signature(client, visit, staff, nurse, icd10):
    encounter_id = start(client, staff, visit)

    response = client.post(f"{API}/encounters/{encounter_id}/scribe", json={"notes": ROUGH}, headers=nurse)

    assert response.status_code == 403


def test_a_finished_visit_cannot_be_drafted_for(client, visit, staff, icd10):
    encounter_id = start(client, staff, visit)
    assert (
        client.post(f"{API}/appointments/{visit['appointment']['id']}/complete", headers=staff["doctor"]).status_code
        == 200
    )

    response = client.post(f"{API}/encounters/{encounter_id}/scribe", json={"notes": ROUGH}, headers=staff["doctor"])

    assert response.status_code == 409


def test_drafting_needs_a_token(client, visit, staff, icd10):
    encounter_id = start(client, staff, visit)

    assert client.post(f"{API}/encounters/{encounter_id}/scribe", json={"notes": ROUGH}).status_code == 401

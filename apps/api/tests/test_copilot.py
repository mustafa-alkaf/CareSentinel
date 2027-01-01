"""The copilot: one question answered from the corpus and one patient's record together.

The case worth building for is the one that needs both halves — "can she have ciprofloxacin?" is a
question about the formulary *and* about this patient's allergies — so most of these tests are
about what happens at the join: a citation of each kind in one answer, a number attributed to the
record that the record does not hold, and a question only one half can answer.
"""

import json
from dataclasses import dataclass, field
from uuid import UUID

import pytest

from app.knowledge.corpus import build_corpus
from app.knowledge.index import build_index, clear_cache
from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy, build_gateway
from app.llm.stub import hashed_vector
from app.llm.types import Completion, Embedding, Generation, Health, LlmUnavailable, Task, Vectors
from app.models.identity import PatientProfile
from app.services.copilot import Unanswered, ask_about_patient
from app.services.previsit import facts_for
from tests.clinic_support import API, MONDAY, start


@pytest.fixture(autouse=True)
def forget_cached_indexes():
    clear_cache()
    yield
    clear_cache()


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
        return Vectors(
            vectors=tuple(hashed_vector(text) for text in request.texts),
            model="fake-embed",
            backend=self.name,
            dimensions=256,
            duration_ms=0.0,
        )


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
def indexed(db_session, gateway):
    build_index(db_session, gateway, corpus=build_corpus())
    db_session.flush()


@pytest.fixture
def recorded(client, visit, staff, icd10, db_session):
    """A patient with a penicillin allergy and a current prescription."""
    patient_id = visit["patient"]["id"]
    encounter_id = start(client, staff, visit)
    allergy = client.post(
        f"{API}/patients/{patient_id}/allergies",
        json={"substance": "Penicillin", "category": "medication", "drug_class": "penicillin", "reaction": "Rash"},
        headers=staff["doctor"],
    )
    assert allergy.status_code == 201, allergy.text
    return {
        "patient": db_session.get(PatientProfile, UUID(patient_id)),
        "patient_id": patient_id,
        "encounter_id": encounter_id,
    }


def _answer(answer="Penicillin allergy recorded; ciprofloxacin is not a penicillin.", citations=(), answered=True):
    return {"answered": answered, "answer": answer, "citations": list(citations)}


def _reference(facts, kind):
    return next(fact.reference for fact in facts if fact.kind == kind)


# --- Both halves, one answer -----------------------------------------------------------------


def test_an_answer_may_cite_a_record_row_and_a_reference_passage_together(
    recorded, db_session, gateway, backend, indexed
):
    """The case the copilot exists for. Neither half answers it alone."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _answer(citations=[_reference(facts, "allergy"), "drug:ciprofloxacin"])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "Can she have ciprofloxacin?", today=MONDAY)

    assert answered.answered
    assert [fact.kind for fact in answered.record] == ["allergy"]
    assert [item.passage.reference for item in answered.reference] == ["drug:ciprofloxacin"]
    assert answered.rests_on_the_record


def test_the_record_is_put_in_front_of_the_reference_data(recorded, db_session, gateway, backend, indexed):
    """A small model attends to the start of its context best, and the record is the half that is
    about this patient."""
    backend.payload = _answer(answered=False)

    ask_about_patient(db_session, gateway, recorded["patient"], "ciprofloxacin", today=MONDAY)

    prompt = [call for call in backend.calls if call.task is Task.COPILOT_ANSWER][0].messages[-1].content
    assert prompt.index("(RECORD)") < prompt.index("(REFERENCE)")


def test_a_question_the_corpus_cannot_cover_is_still_answered_from_the_record(
    recorded, db_session, gateway, backend, indexed
):
    """ "What is she allergic to?" retrieves nothing useful and is fully answerable anyway. An empty
    corpus half is not a refusal here, unlike in the reference assistant where it is the source."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _answer(answer="Penicillin, with a rash.", citations=[_reference(facts, "allergy")])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "What is she allergic to?", today=MONDAY)

    assert answered.answered
    assert answered.record and not answered.reference


def test_a_corpus_that_was_never_embedded_does_not_stop_the_record_half(recorded, db_session, gateway, backend):
    """No index at all. The rows need no embedding, so the question is still answerable."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _answer(answer="Penicillin.", citations=[_reference(facts, "allergy")])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "Allergies?", today=MONDAY)

    assert answered.answered
    assert answered.record


# --- What it is allowed to say -----------------------------------------------------------------


def test_a_number_the_record_does_not_hold_is_refused_when_the_answer_rests_on_the_record(
    recorded, db_session, gateway, backend, indexed
):
    """The pre-visit argument, applied to exactly the answers the record contributed to: there is
    no reading of an invented figure that is safe to show beside a patient's name."""
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    backend.payload = _answer(answer="Her last potassium was 6.8.", citations=[_reference(facts, "allergy")])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "Is her potassium high?", today=MONDAY)

    assert answered.unanswered is Unanswered.INVENTED_A_NUMBER
    assert "6.8" in answered.unsupported_numbers
    assert answered.answer == ""
    assert any("6.8" in warning for warning in answered.warnings)


def test_the_same_number_is_only_flagged_when_nothing_from_the_record_is_cited(
    recorded, db_session, gateway, backend, indexed
):
    """Refusing paraphrase of the reference data would refuse correct answers (ADR 0016), and the
    claim is not about this patient, so it is shown with a warning instead."""
    backend.payload = _answer(answer="The usual dose is 750 mg twice daily.", citations=["drug:ciprofloxacin"])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "ciprofloxacin dose?", today=MONDAY)

    assert answered.answered
    assert "750" in answered.unsupported_numbers
    assert answered.needs_review
    assert not answered.rests_on_the_record


def test_a_number_copied_from_a_cited_source_is_fine(recorded, db_session, gateway, backend, indexed):
    facts = facts_for(db_session, recorded["patient"], today=MONDAY)
    allergy = _reference(facts, "allergy")
    backend.payload = _answer(answer="One allergy is recorded: penicillin, with a rash.", citations=[allergy])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "Allergies?", today=MONDAY)

    assert answered.answered and answered.unsupported_numbers == ()


def test_an_invented_reference_leaves_nothing_to_check_against(recorded, db_session, gateway, backend, indexed):
    backend.payload = _answer(citations=["allergy:00000000-0000-0000-0000-000000000000", "drug:not-a-drug"])

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "Can she have penicillin?", today=MONDAY)

    assert answered.unanswered is Unanswered.UNSUPPORTED
    assert answered.answer == ""


def test_the_model_saying_the_sources_do_not_answer_it_is_a_first_class_answer(
    recorded, db_session, gateway, backend, indexed
):
    backend.payload = _answer(answer="Nothing here says when she last had a chest X-ray.", answered=False)

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "When was her last X-ray?", today=MONDAY)

    assert answered.unanswered is Unanswered.NOT_IN_SOURCES
    assert answered.answer, "what is missing is worth showing"


def test_a_model_that_cannot_be_reached_says_so(recorded, db_session, gateway, backend, indexed):
    backend.error = LlmUnavailable("nothing is listening")

    answered = ask_about_patient(db_session, gateway, recorded["patient"], "Allergies?", today=MONDAY)

    assert answered.unanswered is Unanswered.MODEL_FAILED
    assert answered.shown, "the sources it would have been given are still reported"


def test_with_no_model_installed_the_sources_are_shown_and_nothing_is_written(recorded, db_session):
    """There is no single passage to quote here: an answer is usually the join of a record row and
    a corpus entry, and a template cannot make that join."""
    answered = ask_about_patient(db_session, build_gateway(), recorded["patient"], "Allergies?", today=MONDAY)

    assert not answered.answered
    assert any("No language model is installed" in warning for warning in answered.warnings)


def test_a_patient_with_nothing_recorded_and_nothing_retrieved_is_not_asked_about(
    client, visit, staff, db_session, gateway, backend
):
    patient = db_session.get(PatientProfile, UUID(visit["patient"]["id"]))

    answered = ask_about_patient(db_session, gateway, patient, "Anything?", today=MONDAY)

    assert answered.unanswered is Unanswered.NO_SOURCES
    assert backend.calls == []


# --- Over the API ----------------------------------------------------------------------------


def test_a_doctor_with_a_care_relationship_can_ask(client, recorded, staff):
    response = client.post(
        f"{API}/patients/{recorded['patient_id']}/copilot",
        json={"question": "What is she allergic to?"},
        headers=staff["doctor"],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["question"] == "What is she allergic to?"
    assert body["shown"], "the sources it was given"
    assert body["answered"] is False, "no model is installed in the tests"


def test_a_doctor_without_one_cannot(client, recorded, staff):
    response = client.post(
        f"{API}/patients/{recorded['patient_id']}/copilot",
        json={"question": "What is she allergic to?"},
        headers=staff["other_doctor"],
    )

    assert response.status_code == 403


def test_a_patient_cannot_use_the_copilot(client, recorded, make_token):
    from tests.conftest import bearer

    response = client.post(
        f"{API}/patients/{recorded['patient_id']}/copilot",
        json={"question": "What am I allergic to?"},
        headers=bearer(make_token(roles=["patient"], subject="kc-aisha")),
    )

    assert response.status_code == 403


def test_an_empty_question_is_refused(client, recorded, staff):
    response = client.post(
        f"{API}/patients/{recorded['patient_id']}/copilot", json={"question": "  "}, headers=staff["doctor"]
    )

    assert response.status_code == 422

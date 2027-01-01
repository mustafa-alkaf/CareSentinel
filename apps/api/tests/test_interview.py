"""The adaptive symptom interview: what it asks, what it refuses to ask, and what it claims.

Most of these tests are about the fences rather than the feature. An interview that asks good
questions is pleasant; an interview that asks a frightened person for their own blood pressure, or
that reports a complete symptom history after four questions, is dangerous. So: the model never
chooses or words a question, a question is never asked twice, "unsure" stays unsure, and
`history_is_complete` is true in exactly one situation.
"""

import json
from dataclasses import dataclass, field

import pytest

from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy, build_gateway
from app.llm.types import Completion, Embedding, Generation, Health, LlmUnavailable, Task, Vectors
from app.models.assessment import UrgencyLevel
from app.services.interview import (
    MAX_QUESTIONS,
    Answer,
    Audience,
    Extraction,
    Reply,
    StopReason,
    Transcript,
    _can_ask,
    extract_complaint,
    given_extraction,
    next_turn,
    vocabulary,
)
from app.services.symptom_vocabulary import get_vocabulary
from app.services.triage import Question, assess
from app.services.triage_rules import get_ruleset
from tests.conftest import bearer

ANGINA = "I have had a crushing pain in my chest for forty minutes and it spreads to my jaw."


@dataclass(slots=True)
class _Model:
    """A backend answering with whatever a test puts in `payload`, recording what it was asked."""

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

    def asked(self, task: Task) -> list[Generation]:
        return [call for call in self.calls if call.task is task]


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


@pytest.fixture(scope="module")
def rules():
    return get_ruleset()


@pytest.fixture(scope="module")
def terms():
    """Both symptom vocabularies at once: what the rules can reason about, and what the classifier
    can read. A complaint is written without regard for which of the two it lands in."""
    return get_vocabulary()


def _run(transcript, *, answers, gateway=None, audience=Audience.PATIENT, rules=None, limit=MAX_QUESTIONS):
    """Answer an interview to its end, with `answers` deciding each reply. Returns the last turn.

    `answers` maps a question key to an `Answer` or a number. Anything unlisted is answered no, or
    — for a measurement, which cannot be answered no — unsure, so the interview moves on without a
    number nobody took.
    """
    turns = []
    while True:
        turn = next_turn(transcript, audience=audience, ruleset=rules, gateway=gateway, limit=limit)
        turns.append(turn)
        if turn.finished:
            return turn, turns
        assert turn.question is not None
        fallback = Answer.UNSURE if turn.question.key.startswith("observation:") else Answer.NO
        given = answers.get(turn.question.key, fallback)
        reply = (
            Reply(key=turn.question.key, value=float(given))
            if isinstance(given, int | float)
            else Reply(key=turn.question.key, answer=given)
        )
        transcript = Transcript(
            complaint=transcript.complaint,
            age_years=transcript.age_years,
            extraction=transcript.extraction,
            replies=(*transcript.replies, reply),
        )


# --- Who decides what is asked --------------------------------------------------------------


def test_the_model_is_never_asked_what_to_ask(gateway, backend, rules):
    """The rules choose the question. A model is called only to write the sentence above it."""
    backend.payload = {"sentence": "Thank you for telling me."}

    turn = next_turn(Transcript(complaint=ANGINA), gateway=gateway, ruleset=rules)

    assert turn.question is not None
    assert backend.asked(Task.INTERVIEW_QUESTION)
    # Whatever the model was told, it was not asked to choose or to word anything: the question it
    # was shown is the reviewed text from the rule file, character for character.
    assert turn.question.text == rules.symptoms[turn.question.key.partition(":")[2]].question


def test_the_question_is_the_one_the_rules_rank_first(gateway, rules):
    """No re-ordering here: the interview asks the engine's ordering in order (ADR 0012)."""
    transcript = Transcript(complaint=ANGINA)
    expected = assess(transcript.presentation(), rules).questions[0]

    assert next_turn(transcript, gateway=gateway, ruleset=rules).question == expected


def test_a_preamble_that_asks_something_is_thrown_away(gateway, backend, rules):
    """A second question nobody reviewed, smuggled into the warm-up sentence. Dropped."""
    backend.payload = {"sentence": "That sounds frightening — how long has it been going on?"}

    turn = next_turn(Transcript(complaint=ANGINA), gateway=gateway, ruleset=rules)

    assert turn.preamble == ""
    assert turn.question is not None  # the reviewed question still goes out


def test_a_preamble_is_kept_when_it_only_acknowledges(gateway, backend, rules):
    backend.payload = {"sentence": "That sounds frightening, and you did the right thing telling me."}

    turn = next_turn(Transcript(complaint=ANGINA), gateway=gateway, ruleset=rules)

    assert turn.preamble == "That sounds frightening, and you did the right thing telling me."
    assert turn.preamble_backend == "fake"


def test_the_question_survives_a_model_that_is_not_there(gateway, backend, rules):
    """The preamble is decoration. Losing the model loses the decoration and nothing else."""
    backend.error = LlmUnavailable("nothing is listening")

    turn = next_turn(Transcript(complaint=ANGINA), gateway=gateway, ruleset=rules)

    assert turn.question is not None
    assert turn.preamble == ""


def test_with_no_complaint_no_model_is_called_at_all(gateway, backend, rules):
    """Nothing to acknowledge, so nothing to acknowledge it with."""
    assert next_turn(Transcript(), gateway=gateway, ruleset=rules).question is not None
    assert backend.calls == []


# --- Who is answering ------------------------------------------------------------------------


def test_a_patient_is_never_asked_for_a_measurement(gateway, rules):
    """The first version of this asked somebody at home for their systolic blood pressure."""
    _, turns = _run(Transcript(complaint=ANGINA), answers={}, gateway=gateway, rules=rules)

    asked = [turn.question.key for turn in turns if turn.question is not None]
    assert asked
    instruments = {"systolic_bp", "temperature_c", "heart_rate", "spo2", "respiratory_rate"}
    assert not [key for key in asked if key.partition(":")[2] in instruments]


def test_a_patient_is_asked_for_their_own_age_and_how_long_it_has_lasted(rules):
    """Observations are not all measurements. These need nothing but the person."""
    for name in ("age_years", "symptom_duration_hours", "gestation_weeks"):
        question = Question(key=f"observation:{name}", text="?", level=UrgencyLevel.URGENT, rule_ids=())
        assert _can_ask(question, Audience.PATIENT, rules), name


def test_an_observation_with_nothing_said_about_it_is_not_asked_of_a_patient(rules):
    """The safe default: an observation added to the rules without a decision is clinician-only."""
    unknown = Question(key="observation:not_in_the_rules", text="?", level=UrgencyLevel.URGENT, rule_ids=())

    assert not _can_ask(unknown, Audience.PATIENT, rules)
    assert _can_ask(unknown, Audience.CLINICIAN, rules)


def test_what_a_patient_could_not_be_asked_is_reported(gateway, rules):
    """Unknown, reportable, and nobody's fault — not quietly treated as normal."""
    turn, _ = _run(Transcript(complaint=ANGINA), answers={}, gateway=gateway, rules=rules)

    assert [question.key for question in turn.cannot_ask]
    assert all(question.key.startswith("observation:") for question in turn.cannot_ask)


def test_a_clinician_is_asked_for_measurements(gateway, rules):
    asked = [
        turn.question.key
        for turn in _run(
            Transcript(complaint=ANGINA), answers={}, gateway=gateway, audience=Audience.CLINICIAN, rules=rules
        )[1]
        if turn.question is not None
    ]

    assert [key for key in asked if key.startswith("observation:")]


# --- What the answers do -----------------------------------------------------------------------


def test_a_question_is_never_asked_twice(gateway, rules):
    _, turns = _run(Transcript(complaint=ANGINA), answers={}, gateway=gateway, rules=rules)

    asked = [turn.question.key for turn in turns if turn.question is not None]
    assert len(asked) == len(set(asked))


def test_unsure_leaves_the_rule_undecided_and_is_not_asked_again(gateway, rules):
    """`unsure` is an answer. It is not "no", and it is not a question still waiting."""
    transcript = Transcript(
        complaint=ANGINA,
        replies=(Reply(key="symptom:breathlessness", answer=Answer.UNSURE),),
    )
    presentation = transcript.presentation()

    assert "breathlessness" not in presentation.symptoms
    assert "breathlessness" not in presentation.denied
    turn = next_turn(transcript, gateway=gateway, ruleset=rules)
    assert turn.question is not None
    assert turn.question.key != "symptom:breathlessness"


def test_unsure_overrides_what_was_read_out_of_the_complaint(rules):
    """The person has now said they do not know. Their answer beats a model's reading of it."""
    transcript = Transcript(
        complaint=ANGINA,
        extraction=Extraction(present=("chest_pain",), backend="fake"),
        replies=(Reply(key="symptom:chest_pain", answer=Answer.UNSURE),),
    )

    presentation = transcript.presentation()

    assert "chest_pain" not in presentation.symptoms
    assert "chest_pain" not in presentation.denied


def test_answering_no_to_something_the_complaint_mentioned_rules_it_out(rules):
    transcript = Transcript(
        extraction=Extraction(present=("chest_pain",), backend="fake"),
        replies=(Reply(key="symptom:chest_pain", answer=Answer.NO),),
    )

    presentation = transcript.presentation()

    assert "chest_pain" in presentation.denied
    assert "chest_pain" not in presentation.symptoms


def test_age_reaches_the_rules(rules):
    """Collected and then dropped is the worst of both: the rules stayed undecided on purpose."""
    assert Transcript(age_years=42).presentation().observations == {"age_years": 42.0, "age_months": 504.0}


def test_an_age_under_one_year_does_not_claim_to_know_the_month(rules):
    """ "0" could be three days or eleven months, and the infant rules turn on exactly that."""
    assert Transcript(age_years=0).presentation().observations == {"age_years": 0.0}


def test_a_measurement_answer_reaches_the_rules_as_a_number(rules):
    transcript = Transcript(replies=(Reply(key="observation:systolic_bp", value=82.0),))

    assert transcript.presentation().observations["systolic_bp"] == 82.0


def test_unsure_about_a_measurement_records_nothing(rules):
    transcript = Transcript(replies=(Reply(key="observation:systolic_bp", answer=Answer.UNSURE),))

    assert transcript.presentation().observations == {}


@pytest.mark.parametrize(
    "key, answer, value",
    [
        ("symptom:chest_pain", None, None),
        ("observation:systolic_bp", None, None),
        ("not_a_key", Answer.YES, None),
        ("symptom:", Answer.YES, None),
    ],
)
def test_a_reply_that_answers_nothing_is_refused(key, answer, value):
    with pytest.raises(ValueError):
        Reply(key=key, answer=answer, value=value)


# --- How it ends -------------------------------------------------------------------------------


def test_an_emergency_stops_the_interview(gateway, rules):
    """Nobody with a possible heart attack should be asked six more questions."""
    turn, turns = _run(
        Transcript(complaint=ANGINA, extraction=Extraction(present=("chest_pain",), backend="fake")),
        answers={
            "symptom:pain_radiating_to_arm_or_jaw": Answer.YES,
            "symptom:sweating": Answer.YES,
            "symptom:nausea": Answer.YES,
        },
        gateway=gateway,
        rules=rules,
    )

    assert turn.stop_reason is StopReason.EMERGENCY
    assert turn.level is UrgencyLevel.EMERGENCY
    assert turn.question is None
    assert len(turns) - 1 < MAX_QUESTIONS


def test_an_emergency_never_claims_a_complete_history(gateway, rules):
    """When a rule fires the engine stops proposing questions, which is not the same as having
    asked everything. Reading it as "complete" would turn four answers into a systematic history
    and every unasked symptom into an absent one."""
    turn, _ = _run(
        Transcript(complaint=ANGINA, extraction=Extraction(present=("chest_pain",), backend="fake")),
        answers={
            "symptom:pain_radiating_to_arm_or_jaw": Answer.YES,
            "symptom:sweating": Answer.YES,
            "symptom:nausea": Answer.YES,
        },
        gateway=gateway,
        rules=rules,
    )

    assert turn.stop_reason is StopReason.EMERGENCY
    assert not turn.history_is_complete


def test_the_cap_is_reported_as_an_incomplete_history(gateway, rules):
    turn, turns = _run(Transcript(complaint=ANGINA), answers={}, gateway=gateway, rules=rules)

    assert turn.stop_reason is StopReason.QUESTION_LIMIT
    assert turn.transcript.questions_asked == MAX_QUESTIONS
    assert not turn.history_is_complete


def test_running_out_of_questions_is_the_one_complete_history(gateway, rules):
    """Answering every question a patient can be asked, with the cap lifted out of the way."""
    turn, turns = _run(Transcript(), answers={}, gateway=gateway, rules=rules, limit=200)

    assert turn.stop_reason is StopReason.NOTHING_LEFT_TO_ASK
    assert turn.history_is_complete
    assert len([t for t in turns if t.question is not None]) > MAX_QUESTIONS


def test_a_complete_history_turns_unasked_symptoms_into_absent_ones(gateway, rules):
    """This is what the claim is for, and why it must not be made lightly."""
    turn, _ = _run(Transcript(), answers={}, gateway=gateway, audience=Audience.CLINICIAN, rules=rules, limit=200)

    assert turn.history_is_complete
    # With the history claimed complete the rules can decide what they could not before, so far
    # fewer of them are left hanging than at the cap.
    assert len(turn.assessment.undecided) < len(rules.rules)


def test_the_limit_is_what_stops_it_not_the_rules(gateway, rules):
    turn, turns = _run(Transcript(), answers={}, gateway=gateway, rules=rules, limit=3)

    assert turn.stop_reason is StopReason.QUESTION_LIMIT
    assert len([t for t in turns if t.question is not None]) == 3


# --- Reading the opening complaint ---------------------------------------------------------------


def test_a_name_outside_the_vocabulary_is_dropped_and_reported(gateway, backend, rules, terms):
    """A model inventing "crushing_chest_pressure" must not invent a rule input."""
    backend.payload = {"present": ["chest_pain", "crushing_chest_pressure"], "denied": []}

    extraction = extract_complaint(gateway, ANGINA, vocabulary=terms)

    assert extraction.present == ("chest_pain",)
    assert extraction.unrecognised == ("crushing_chest_pressure",)


def test_a_name_in_both_lists_is_dropped_from_both(gateway, backend, rules, terms):
    """A contradiction is not information. The question for it is then asked, which is right."""
    backend.payload = {"present": ["chest_pain"], "denied": ["chest_pain"]}

    extraction = extract_complaint(gateway, ANGINA, vocabulary=terms)

    assert extraction.present == ()
    assert extraction.denied == ()
    assert extraction.contradictory == ("chest_pain",)


def test_names_are_tidied_before_they_are_checked(gateway, backend, rules, terms):
    backend.payload = {"present": ["Chest Pain", "chest-pain"], "denied": []}

    assert extract_complaint(gateway, ANGINA, vocabulary=terms).present == ("chest_pain",)


def test_a_complaint_that_cannot_be_read_starts_an_interview_anyway(gateway, backend, rules, terms):
    """Worse, and still working. The interview begins from its first question instead."""
    backend.error = LlmUnavailable("nothing is listening")

    extraction = extract_complaint(gateway, ANGINA, vocabulary=terms)

    assert extraction == Extraction()
    assert next_turn(Transcript(complaint=ANGINA, extraction=extraction), ruleset=rules).question is not None


def test_an_empty_complaint_never_reaches_a_model(gateway, backend, rules, terms):
    assert extract_complaint(gateway, "   ", vocabulary=terms) == Extraction()
    assert backend.calls == []


def test_a_pasted_document_cannot_become_the_prompt(gateway, backend, rules, terms):
    backend.payload = {"present": [], "denied": []}

    extract_complaint(gateway, "chest pain " * 5000, vocabulary=terms)

    said = backend.asked(Task.SYMPTOM_EXTRACTION)[0].messages[-1].content
    assert len(said.split("WHAT THE PERSON SAID: ")[1]) <= 2000


def test_the_vocabulary_is_given_to_the_model(gateway, backend, rules, terms):
    """It cannot stay inside the list if it is never shown the list."""
    backend.payload = {"present": [], "denied": []}

    extract_complaint(gateway, ANGINA, vocabulary=terms)

    prompt = backend.asked(Task.SYMPTOM_EXTRACTION)[0].messages[-1].content
    assert "TERM chest_pain — " in prompt
    # Both halves are shown: a red-flag symptom the classifier has no column for, and a dataset
    # column no rule asks about. Reading a complaint into one of them throws the other away.
    assert "TERM non_blanching_rash — " in prompt
    assert "TERM itching — " in prompt
    assert set(vocabulary()) == set(terms.terms)
    assert set(rules.symptoms) < set(terms.terms)


def test_an_extraction_handed_back_is_checked_again(terms):
    """The vocabulary is a boundary, and what crosses it is checked whoever sent it."""
    given = given_extraction(["chest_pain", "made_up"], ["nausea"], vocabulary=terms)

    assert given.present == ("chest_pain",)
    assert given.denied == ("nausea",)
    assert given.unrecognised == ("made_up",)
    assert given.backend == ""  # nobody can claim a model read it


def test_the_offline_reader_names_only_what_was_actually_said(terms):
    """No model installed. A word-matcher must be strict or it seeds the interview with guesses."""
    offline = build_gateway()

    assert extract_complaint(offline, ANGINA, vocabulary=terms).present == ("chest_pain",)
    assert extract_complaint(offline, "I feel awful and I cannot cope", vocabulary=terms).present == ()


def test_an_offline_reading_is_not_reported_as_a_real_one(terms):
    assert not extract_complaint(build_gateway(), ANGINA, vocabulary=terms).is_real


# --- Over the API ---------------------------------------------------------------------------------


@pytest.fixture
def patient(make_token):
    return bearer(make_token(roles=["patient"], subject="kc-aisha"))


@pytest.fixture
def clinician(make_token):
    return bearer(make_token(roles=["nurse"], subject="kc-nurse"))


def test_the_interview_starts_from_a_complaint(client, patient):
    response = client.post("/api/v1/assistant/interview", json={"complaint": ANGINA}, headers=patient)

    assert response.status_code == 200
    body = response.json()
    assert body["question"]["text"]
    assert body["question"]["kind"] in {"symptom", "fact", "observation"}
    assert body["extraction"]["present"] == ["chest_pain"]
    assert body["questions_asked"] == 0
    assert body["red_flags"]["ruleset_version"]
    assert not body["finished"]


def test_the_reply_carries_everything_the_next_request_needs(client, patient):
    first = client.post("/api/v1/assistant/interview", json={"complaint": ANGINA}, headers=patient).json()

    second = client.post(
        "/api/v1/assistant/interview",
        json={
            "complaint": ANGINA,
            "extraction": {"present": first["extraction"]["present"], "denied": first["extraction"]["denied"]},
            "replies": [{"key": first["question"]["key"], "answer": "no"}],
        },
        headers=patient,
    )

    assert second.status_code == 200
    assert second.json()["question"]["key"] != first["question"]["key"]
    assert second.json()["questions_asked"] == 1


def test_a_patient_cannot_take_the_clinician_interview(client, patient):
    """It asks for a respiratory rate. A number answered from memory is worse than none."""
    response = client.post(
        "/api/v1/assistant/interview",
        json={"complaint": ANGINA, "audience": "clinician"},
        headers=patient,
    )

    assert response.status_code == 403


def test_a_nurse_can(client, clinician):
    response = client.post(
        "/api/v1/assistant/interview",
        json={"complaint": ANGINA, "audience": "clinician"},
        headers=clinician,
    )

    assert response.status_code == 200
    assert [q for q in response.json()["question"]["key"]]


def test_the_same_question_cannot_be_answered_twice(client, patient):
    response = client.post(
        "/api/v1/assistant/interview",
        json={
            "complaint": ANGINA,
            "replies": [
                {"key": "symptom:breathlessness", "answer": "no"},
                {"key": "symptom:breathlessness", "answer": "yes"},
            ],
        },
        headers=patient,
    )

    assert response.status_code == 422


def test_a_reply_to_something_outside_the_vocabulary_is_refused(client, patient):
    response = client.post(
        "/api/v1/assistant/interview",
        json={"complaint": ANGINA, "replies": [{"key": "diagnosis:heart_attack", "answer": "yes"}]},
        headers=patient,
    )

    assert response.status_code == 422


def test_an_interview_without_a_token_is_refused(client):
    assert client.post("/api/v1/assistant/interview", json={"complaint": ANGINA}).status_code == 401


def test_the_offline_notice_says_the_complaint_was_matched_not_read(client, patient):
    """No model is installed in the tests, and the screen has to say so."""
    body = client.post("/api/v1/assistant/interview", json={"complaint": ANGINA}, headers=patient).json()

    assert "matched word by word" in body["notice"]


def test_the_vocabulary_is_published(client, patient):
    body = client.get("/api/v1/assistant/interview/vocabulary", headers=patient).json()

    assert body["symptoms"]["chest_pain"]
    assert body["ruleset_version"]


def test_an_emergency_comes_back_with_the_rule_that_fired(client, patient):
    """What the person is shown at the end of an emergency is the rule's reviewed advice."""
    body = client.post(
        "/api/v1/assistant/interview",
        json={
            "complaint": ANGINA,
            "replies": [
                {"key": "symptom:chest_pain", "answer": "yes"},
                {"key": "symptom:pain_radiating_to_arm_or_jaw", "answer": "yes"},
                {"key": "symptom:sweating", "answer": "yes"},
                {"key": "symptom:nausea", "answer": "yes"},
            ],
        },
        headers=patient,
    ).json()

    assert body["finished"]
    assert body["stop_reason"] == "emergency"
    assert not body["history_is_complete"]
    assert body["red_flags"]["level"] == "emergency"
    assert body["red_flags"]["fired"]
    assert body["red_flags"]["fired"][0]["advice"]
    assert body["red_flags"]["notice"]


# --- From an interview to a decision ---------------------------------------------------------


@pytest.fixture
def ranked():
    """A stand-in classifier. The real bundle is a build artifact, and a test that needed one
    would be a test of the training pipeline rather than of this endpoint."""
    from app.api.deps import get_ranker
    from app.main import app as fastapi_app
    from app.ml.bundle import Candidate

    class Ranker:
        def top(self, symptoms: list[str], k: int = 5) -> tuple[Candidate, ...]:
            return (Candidate(label="Heart attack", probability=0.62, rank=1),)

    fastapi_app.dependency_overrides[get_ranker] = Ranker
    yield Ranker()
    fastapi_app.dependency_overrides.pop(get_ranker, None)


def _decide(client, headers, **extra):
    payload = {"complaint": ANGINA, "disclaimer_acknowledged": True, **extra}
    return client.post("/api/v1/assistant/interview/decide", json=payload, headers=headers)


def test_a_transcript_becomes_a_decision_with_the_rules_behind_it(client, patient, ranked):
    body = _decide(
        client,
        patient,
        replies=[
            {"key": "symptom:chest_pain", "answer": "yes"},
            {"key": "symptom:pain_radiating_to_arm_or_jaw", "answer": "yes"},
            {"key": "symptom:sweating", "answer": "yes"},
            {"key": "symptom:nausea", "answer": "yes"},
        ],
    ).json()

    assert body["level"] == "emergency"
    assert body["decided_by"] == "red_flag"
    assert body["red_flags"]["fired"]
    assert body["explanation"]["text"]
    assert body["assessment_id"]
    assert body["notice"]


def test_the_decision_is_recorded_and_the_words_are_not(client, patient, ranked, db_session):
    """A model's sentence is a rendering of the record, not part of it."""
    from app.models.assessment import TriageResult

    body = _decide(client, patient, replies=[{"key": "symptom:chest_pain", "answer": "yes"}]).json()

    stored = db_session.query(TriageResult).one()
    assert str(stored.assessment_id) == body["assessment_id"]
    assert stored.urgency_level.value == body["level"]
    assert stored.summary == body["summary"]
    assert body["explanation"]["text"] not in (stored.summary, *[str(rule) for rule in stored.matched_rules])


def test_the_decision_survives_the_request_that_made_it(client, patient, ranked, db_session):
    """Flushed is not stored.

    The reply names an assessment id, so that row has to be there once the request's session has
    gone. Rolling back here is exactly what closing an uncommitted session does, which is why a
    test that only reads back inside the same transaction cannot tell the difference.
    """
    from app.models.assessment import TriageResult

    body = _decide(client, patient, replies=[{"key": "symptom:chest_pain", "answer": "yes"}]).json()

    db_session.rollback()

    stored = db_session.query(TriageResult).one()
    assert str(stored.assessment_id) == body["assessment_id"]


def test_a_model_call_made_while_only_reading_is_still_logged(client, patient, db_session):
    """The interview writes nothing of its own, and the log of what a model did is not its own.

    A call record flushed into the request's transaction goes when that transaction goes, which
    silently emptied the log for every assistant feature that only reads.
    """
    from app.llm.recording import call_count

    client.post("/api/v1/assistant/interview", json={"complaint": ANGINA}, headers=patient)

    db_session.rollback()

    assert call_count(db_session) >= 1


def test_a_triage_without_the_disclaimer_is_refused(client, patient, ranked):
    response = client.post(
        "/api/v1/assistant/interview/decide",
        json={"complaint": ANGINA, "disclaimer_acknowledged": False},
        headers=patient,
    )

    assert response.status_code == 422


def test_an_incomplete_interview_says_so_on_the_decision(client, patient, ranked):
    """The cap, or a patient who cannot be asked for measurements, leaves the history incomplete —
    and the answer has to carry that rather than read as a conclusion."""
    body = _decide(client, patient).json()

    assert not body["history_is_complete"]
    assert body["unanswered"]


def test_the_classifier_never_sees_a_symptom_it_has_no_column_for(client, patient, ranked):
    body = _decide(
        client,
        patient,
        replies=[{"key": "symptom:non_blanching_rash", "answer": "yes"}],
    ).json()

    assert "non_blanching_rash" in body["unmapped_symptoms"]


def test_the_differential_reports_conditions_with_how_soon_they_are_seen(client, patient, ranked):
    body = _decide(client, patient, replies=[{"key": "symptom:chest_pain", "answer": "yes"}]).json()

    assert body["differential"]
    assert body["differential"][0]["label"] == "Heart attack"
    assert body["differential"][0]["urgency"]


def test_deciding_needs_a_token(client, ranked):
    assert _decide(client, {}).status_code == 401


def test_a_patient_cannot_ask_for_the_clinician_audience_here_either(client, patient, ranked):
    assert _decide(client, patient, audience="clinician").status_code == 403


def test_without_a_trained_model_the_endpoint_says_what_to_run(client, patient, monkeypatch):
    """The bundle is a build artifact, so it may simply not be there. That is an instruction, not
    a server fault."""
    from app.api import deps

    monkeypatch.setattr(deps, "_symptom_ranker", lambda: (_ for _ in ()).throw(FileNotFoundError("no bundle")))

    response = _decide(client, patient)

    assert response.status_code == 503
    assert "make train" in response.json()["detail"]

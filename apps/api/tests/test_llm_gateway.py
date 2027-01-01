"""The model gateway: redaction, the offline stub, typed answers, repair, and the call log."""

import json
from dataclasses import dataclass, field
from datetime import date

import httpx
import pytest
from pydantic import BaseModel, Field

from app.llm import redaction
from app.llm.gateway import Answer, Gateway, LoggingRecorder, ModelPolicy, build_gateway, choose_backend
from app.llm.ollama import OllamaBackend
from app.llm.recording import TEXT_LIMIT, DatabaseRecorder, call_count, task_stats
from app.llm.stub import STUB_NOTICE, StubBackend, hashed_vector, registered_tasks
from app.llm.types import (
    CallRecord,
    Completion,
    Embedding,
    Generation,
    Health,
    LlmInvalidOutput,
    LlmModelMissing,
    LlmTimeout,
    LlmUnavailable,
    Message,
    Task,
    Vectors,
)


class Extraction(BaseModel):
    """A small schema with everything the gateway has to handle: enum, list, number, string."""

    symptoms: list[str]
    confidence: float = Field(ge=0.0, le=1.0)
    urgency: str = Field(json_schema_extra={"enum": ["routine", "soon", "urgent", "emergency"]})


def ask(backend, **kwargs) -> Gateway:
    return Gateway(
        backend=backend,
        models=ModelPolicy(default="test-model", embedding="test-embed", per_task={}),
        recorder=kwargs.pop("recorder", LoggingRecorder()),
        **kwargs,
    )


@dataclass
class ScriptedBackend:
    """A backend that answers from a list, so a sequence of bad answers can be rehearsed."""

    answers: list[str | Exception]
    name: str = "scripted"
    seen: list[Generation] = field(default_factory=list)

    def health(self) -> Health:
        return Health(backend=self.name, reachable=True)

    def generate(self, request: Generation) -> Completion:
        self.seen.append(request)
        answer = self.answers[min(len(self.seen), len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return Completion(text=answer, model="test-model", backend=self.name, duration_ms=1.0)

    def embed(self, request: Embedding) -> Vectors:
        raise LlmUnavailable("this backend does not embed")


@dataclass
class CollectingRecorder:
    records: list[CallRecord] = field(default_factory=list)

    def record(self, record: CallRecord) -> None:
        self.records.append(record)


# --- Redaction ------------------------------------------------------------------------


def test_patterned_identifiers_are_removed_wherever_they_appear():
    text = (
        "Aisha Rahman (CS-7KQ2-M9XA, aisha.rahman@example.org, +44 7700 900123) "
        "born 1984-07-02, record 4f2a1c3e-9b7d-4a61-8f30-2c5e7a9b1d3f"
    )
    cleaned = redaction.redact(text)
    for identifier in ("CS-7KQ2-M9XA", "aisha.rahman@example.org", "900123", "1984-07-02", "4f2a1c3e"):
        assert identifier not in cleaned
    assert "[mrn]" in cleaned and "[email]" in cleaned and "[date]" in cleaned and "[id]" in cleaned


def test_redaction_keeps_the_clinical_content_that_makes_a_log_worth_keeping():
    text = "Fever 39.2C for 3 days, SpO2 94% on air, respiratory rate 22, NEWS2 7, since 2024."
    assert redaction.redact(text) == text


def test_names_are_removed_only_when_the_caller_names_them():
    text = "Aisha Rahman reports a cough. Rahman has no allergies."
    assert "Aisha" in redaction.redact(text)
    cleaned = redaction.Redactor.for_patient("Aisha Rahman")(text)
    assert "Aisha" not in cleaned and "Rahman" not in cleaned
    assert "cough" in cleaned and "allergies" in cleaned


def test_a_name_is_never_redacted_out_of_the_middle_of_a_word():
    cleaned = redaction.Redactor.for_patient("Ng")("coughing and vomiting")
    assert cleaned == "coughing and vomiting"


def test_a_clinical_word_used_as_a_name_is_left_alone_rather_than_blinding_every_log():
    cleaned = redaction.Redactor.for_patient("Fever")("Fever for two days")
    assert "Fever" in cleaned


def test_redaction_is_idempotent_so_a_record_can_pass_through_it_twice():
    once = redaction.redact("mail me at a.b@example.org on 2027-01-01")
    assert redaction.redact(once) == once


@pytest.mark.parametrize(
    ("age", "band"),
    [
        (0, "under 1"),
        (3, "1-4"),
        (11, "5-11"),
        (17, "12-17"),
        (39, "18-39"),
        (64, "40-64"),
        (79, "65-79"),
        (92, "80 and over"),
    ],
)
def test_ages_generalize_to_bands(age, band):
    assert redaction.age_band(age) == band


def test_an_unknown_age_says_unknown_rather_than_guessing():
    assert redaction.age_band(None) == "unknown"
    assert redaction.age_band_on(None, date(2027, 1, 1)) == "unknown"
    assert redaction.age_band_on(date(1984, 7, 2), date(2027, 1, 1)) == "40-64"


# --- The offline stub -----------------------------------------------------------------


def _unwritten_task() -> Task:
    """A task no feature has written an offline answer for yet, so the synthesised one is used.

    Named this way round on purpose: as features land, each registers a real fallback, and this
    test must follow them rather than assert against a task that now has one. When the last task
    is claimed, there is nothing left for the synthesiser to do and the test skips itself.
    """
    for task in Task:
        if task not in registered_tasks():
            return task
    pytest.skip("every task now has a written offline answer")


def test_the_stub_answers_in_the_required_shape_without_a_model():
    answer = ask(StubBackend()).ask(_unwritten_task(), [Message("user", "fever")], Extraction)
    assert isinstance(answer.value, Extraction)
    assert answer.value.urgency in {"routine", "soon", "urgent", "emergency"}


def test_a_stub_answer_says_so_in_its_text_and_in_its_label():
    answer = ask(StubBackend()).ask(_unwritten_task(), [Message("user", "fever")], Extraction)
    assert answer.is_real is False
    assert answer.completion.backend == "stub"
    assert answer.completion.is_real is False
    free = ask(StubBackend()).generate(Task.DIAGNOSTIC, [Message("user", "hello")])
    assert free.text == STUB_NOTICE and "no local model" in free.text


def test_the_stub_is_deterministic_so_a_test_run_twice_agrees_with_itself():
    task = _unwritten_task()
    first = ask(StubBackend()).ask(task, [Message("user", "why")], Extraction)
    second = ask(StubBackend()).ask(task, [Message("user", "why")], Extraction)
    assert first.value == second.value


def test_the_stub_refuses_a_schema_it_cannot_honestly_fill():
    backend = StubBackend()
    with pytest.raises(LlmInvalidOutput):
        backend.generate(Generation(task=Task.DIAGNOSTIC, messages=(Message("user", "x"),), schema={"type": "any"}))


def test_every_registered_fallback_belongs_to_a_known_task():
    assert registered_tasks() <= set(Task)


def test_offline_vectors_put_shared_wording_close_and_strangers_far_apart():
    def cosine(a: str, b: str) -> float:
        left, right = hashed_vector(a), hashed_vector(b)
        return sum(x * y for x, y in zip(left, right, strict=True))

    assert cosine("fever and cough", "fever and cough") == pytest.approx(1.0)
    assert cosine("fever and cough for three days", "fever, cough and a sore throat") > 0.3
    assert cosine("fever and cough", "sprained ankle after football") == pytest.approx(0.0)


def test_an_empty_passage_gets_a_vector_that_cannot_pretend_to_match():
    assert set(hashed_vector("the and of")) == {0.0}


def test_the_stub_embeds_a_whole_batch_at_once():
    vectors = ask(StubBackend()).embed(["fever", "cough", "rash"])
    assert len(vectors.vectors) == 3 and vectors.backend == "stub"
    assert all(len(vector) == vectors.dimensions for vector in vectors.vectors)


# --- Typed answers and repair -----------------------------------------------------------


def test_a_valid_answer_is_parsed_and_returned_with_its_provenance():
    payload = json.dumps({"symptoms": ["fever"], "confidence": 0.8, "urgency": "urgent"})
    answer = ask(ScriptedBackend([payload])).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    assert isinstance(answer, Answer)
    assert answer.value.symptoms == ["fever"] and answer.value.confidence == 0.8
    assert answer.completion.attempts == 1


@pytest.mark.parametrize(
    "wrapped",
    [
        'Here is the result:\n```json\n{"symptoms": ["fever"], "confidence": 0.5, "urgency": "soon"}\n```',
        'Sure! {"symptoms": ["fever"], "confidence": 0.5, "urgency": "soon"} Hope that helps.',
    ],
)
def test_json_is_recovered_from_the_prose_models_wrap_it_in(wrapped):
    answer = ask(ScriptedBackend([wrapped])).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    assert answer.value.urgency == "soon"


def test_an_answer_in_the_wrong_shape_is_sent_back_with_what_was_wrong_with_it():
    backend = ScriptedBackend(
        ["I think it is probably flu.", json.dumps({"symptoms": [], "confidence": 0.1, "urgency": "routine"})]
    )
    answer = ask(backend).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    assert answer.completion.attempts == 2
    assert len(backend.seen) == 2
    repair = backend.seen[1].messages[-1].content
    assert "JSON only" in repair
    # The model is shown its own answer, which is what gets it to correct rather than repeat.
    assert backend.seen[1].messages[-2].content == "I think it is probably flu."


def test_a_model_that_never_answers_in_shape_fails_rather_than_returning_something_invented():
    backend = ScriptedBackend(["not json", "still not json", "nor this"])
    with pytest.raises(LlmInvalidOutput):
        ask(backend).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    assert len(backend.seen) == 2, "two attempts, then stop"


def test_a_field_out_of_range_counts_as_the_wrong_shape():
    backend = ScriptedBackend([json.dumps({"symptoms": [], "confidence": 7.5, "urgency": "routine"})])
    with pytest.raises(LlmInvalidOutput, match="confidence"):
        ask(backend).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)


def test_a_backend_failure_is_not_retried_and_reaches_the_caller_unchanged():
    backend = ScriptedBackend([LlmTimeout("llama3.1 did not answer within 120s")])
    with pytest.raises(LlmTimeout):
        ask(backend).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    assert len(backend.seen) == 1


# --- The call record ---------------------------------------------------------------------


def test_every_call_is_recorded_with_its_timing_and_its_backend():
    recorder = CollectingRecorder()
    payload = json.dumps({"symptoms": ["fever"], "confidence": 0.8, "urgency": "urgent"})
    ask(ScriptedBackend([payload]), recorder=recorder).ask(
        Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction
    )
    [record] = recorder.records
    assert record.task is Task.SYMPTOM_EXTRACTION and record.succeeded
    assert record.backend == "scripted" and record.model == "test-model"
    assert record.duration_ms >= 0.0


def test_a_failed_call_is_recorded_too_with_the_kind_of_failure():
    recorder = CollectingRecorder()
    with pytest.raises(LlmUnavailable):
        ask(ScriptedBackend([LlmUnavailable("nothing is listening")]), recorder=recorder).ask(
            Task.COPILOT_ANSWER, [Message("user", "why")], Extraction
        )
    [record] = recorder.records
    assert record.succeeded is False and record.error_code == "llm_unavailable"
    assert "nothing is listening" in (record.error_detail or "")


def test_what_is_written_down_is_redacted_even_though_what_was_sent_was_not():
    recorder = CollectingRecorder()
    backend = ScriptedBackend([json.dumps({"symptoms": ["fever"], "confidence": 0.5, "urgency": "soon"})])
    gateway = ask(backend, recorder=recorder).about("Aisha Rahman")
    gateway.ask(
        Task.PRE_VISIT_SUMMARY,
        [Message("user", "Aisha Rahman, CS-7KQ2-M9XA, born 1984-07-02, has a fever")],
        Extraction,
    )
    [record] = recorder.records
    assert "Aisha" not in record.prompt_redacted and "CS-7KQ2-M9XA" not in record.prompt_redacted
    assert "1984-07-02" not in record.prompt_redacted
    assert "fever" in record.prompt_redacted, "the clinical detail is the point of keeping it"
    # What the model was sent still had the record in it: redaction is for the log, not the prompt.
    assert "Aisha Rahman" in backend.seen[0].messages[0].content


def test_text_can_be_kept_out_of_the_log_entirely():
    recorder = CollectingRecorder()
    backend = ScriptedBackend([json.dumps({"symptoms": [], "confidence": 0.0, "urgency": "routine"})])
    ask(backend, recorder=recorder, keep_text=False).ask(
        Task.SCRIBE_NOTE, [Message("user", "a long dictated note")], Extraction
    )
    [record] = recorder.records
    assert record.prompt_redacted == "" and record.output_redacted == ""


def test_a_recorder_that_breaks_does_not_cost_the_clinician_their_answer(caplog):
    @dataclass
    class BrokenRecorder:
        def record(self, record: CallRecord) -> None:
            raise RuntimeError("the database is away")

    payload = json.dumps({"symptoms": ["fever"], "confidence": 0.8, "urgency": "urgent"})
    answer = ask(ScriptedBackend([payload]), recorder=BrokenRecorder()).ask(
        Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction
    )
    assert answer.value.symptoms == ["fever"]
    assert "llm_call_not_recorded" in caplog.text


def test_call_records_reach_the_database_and_read_back_as_figures(session_factory, db_session):
    recorder = DatabaseRecorder(session_factory, request_id="req-1")
    payload = json.dumps({"symptoms": ["fever"], "confidence": 0.8, "urgency": "urgent"})
    gateway = ask(ScriptedBackend([payload]), recorder=recorder)
    gateway.ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    with pytest.raises(LlmUnavailable):
        ask(ScriptedBackend([LlmUnavailable("down")]), recorder=recorder).ask(
            Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction
        )

    assert call_count(db_session) == 2
    [stats] = task_stats(db_session)
    assert stats.task == Task.SYMPTOM_EXTRACTION.value
    assert stats.calls == 2 and stats.failures == 1
    assert stats.failure_rate == 0.5
    assert stats.stubbed == 0


def test_a_long_prompt_is_clipped_in_the_log_and_says_how_much_was_dropped(session_factory, db_session):
    recorder = DatabaseRecorder(session_factory)
    long_prompt = "fever " * (TEXT_LIMIT // 2)
    payload = json.dumps({"symptoms": [], "confidence": 0.0, "urgency": "routine"})
    ask(ScriptedBackend([payload]), recorder=recorder).ask(
        Task.KNOWLEDGE_ANSWER, [Message("user", long_prompt)], Extraction
    )
    from app.models.governance import LlmCall

    stored = db_session.query(LlmCall).one()
    assert len(stored.prompt_redacted) < len(long_prompt)
    assert "more characters]" in stored.prompt_redacted


def test_stub_answers_are_counted_separately_so_they_cannot_pass_as_results(session_factory, db_session):
    recorder = DatabaseRecorder(session_factory)
    ask(StubBackend(), recorder=recorder).ask(_unwritten_task(), [Message("user", "fever")], Extraction)
    [stats] = task_stats(db_session)
    assert stats.stubbed == 1 and stats.models == ("stub",)


# --- Which model answers -------------------------------------------------------------------


def test_a_task_can_be_given_its_own_model_without_touching_any_feature():
    policy = ModelPolicy(default="big", embedding="embed", per_task={Task.SYMPTOM_EXTRACTION.value: "small"})
    assert policy.for_task(Task.SYMPTOM_EXTRACTION) == "small"
    assert policy.for_task(Task.COPILOT_ANSWER) == "big"


def test_the_model_asked_for_is_the_model_the_request_carries():
    backend = ScriptedBackend([json.dumps({"symptoms": [], "confidence": 0.0, "urgency": "routine"})])
    gateway = Gateway(
        backend=backend,
        models=ModelPolicy(default="big", embedding="e", per_task={Task.SCRIBE_NOTE.value: "small"}),
        recorder=LoggingRecorder(),
    )
    gateway.ask(Task.SCRIBE_NOTE, [Message("user", "note")], Extraction)
    assert backend.seen[0].model == "small"


# --- The Ollama backend --------------------------------------------------------------------


def ollama_with(handler) -> OllamaBackend:
    return OllamaBackend(
        base_url="http://localhost:11434",
        model="llama3.1:8b",
        embedding_model="nomic-embed-text",
        transport=httpx.MockTransport(handler),
    )


def test_a_generation_is_asked_for_in_one_shot_constrained_by_the_schema():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        seen["path"] = request.url.path
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": '{"symptoms": ["fever"], "confidence": 0.9, "urgency": "urgent"}',
                },
                "prompt_eval_count": 31,
                "eval_count": 12,
                "done_reason": "stop",
            },
        )

    answer = ask(ollama_with(handler)).ask(Task.SYMPTOM_EXTRACTION, [Message("user", "fever")], Extraction)
    assert answer.value.symptoms == ["fever"]
    assert answer.completion.prompt_tokens == 31 and answer.completion.completion_tokens == 12
    assert answer.is_real is True
    assert seen["path"] == "/api/chat"
    assert seen["stream"] is False
    assert seen["format"] == Extraction.model_json_schema(), "decoding is constrained to the schema"
    assert seen["options"] == {"temperature": 0.0, "seed": 20, "num_predict": 800}


def test_an_answer_cut_off_at_the_token_limit_is_marked_as_such():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "half an ans"}, "done_reason": "length"})

    completion = ask(ollama_with(handler)).generate(Task.DIAGNOSTIC, [Message("user", "hello")])
    assert completion.truncated is True


def test_nothing_listening_is_reported_as_unavailable_not_as_a_crash():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(LlmUnavailable, match="not reachable"):
        ask(ollama_with(handler)).generate(Task.DIAGNOSTIC, [Message("user", "hello")])


def test_a_model_that_is_not_pulled_says_how_to_pull_it():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": 'model "llama3.1:8b" not found'})

    # The gateway asks for the model its policy names, so that is the one the advice names too.
    with pytest.raises(LlmModelMissing, match="ollama pull test-model"):
        ask(ollama_with(handler)).generate(Task.DIAGNOSTIC, [Message("user", "hello")])


def test_a_model_that_takes_too_long_is_a_timeout_not_an_empty_answer():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    with pytest.raises(LlmTimeout, match="did not answer"):
        ask(ollama_with(handler)).generate(Task.DIAGNOSTIC, [Message("user", "hello")])


def test_an_empty_answer_is_a_failure_rather_than_an_empty_summary():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "   "}})

    with pytest.raises(LlmInvalidOutput, match="empty"):
        ask(ollama_with(handler)).generate(Task.DIAGNOSTIC, [Message("user", "hello")])


def test_embeddings_come_back_as_one_vector_per_text():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        # The gateway's policy names the embedding model, not the backend's own default.
        assert request.url.path == "/api/embed" and body["model"] == "test-embed"
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3] for _ in body["input"]]})

    vectors = ask(ollama_with(handler)).embed(["fever", "cough"])
    assert vectors.dimensions == 3 and len(vectors.vectors) == 2


def test_a_short_batch_of_embeddings_is_a_failure_rather_than_a_silent_misalignment():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})

    with pytest.raises(LlmInvalidOutput, match="for 2 texts"):
        ask(ollama_with(handler)).embed(["fever", "cough"])


def test_health_lists_what_is_installed_and_what_is_missing():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "llama3.1:8b"}]})

    health = ollama_with(handler).health()
    assert health.reachable and health.models == ("llama3.1:8b",)
    assert health.missing == ("nomic-embed-text",)
    assert "ollama pull nomic-embed-text" in health.detail


def test_health_says_plainly_when_ollama_is_not_running():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    health = ollama_with(handler).health()
    assert health.reachable is False and health.models == ()


@pytest.mark.parametrize(
    ("installed", "wanted", "present"),
    [
        (("llama3.1:8b",), "llama3.1:8b", True),
        (("llama3.1:8b",), "llama3.1", True),
        (("llama3.1:8b",), "llama3.1:70b", False),
        (("nomic-embed-text:latest",), "nomic-embed-text", True),
    ],
)
def test_a_model_tag_is_part_of_the_models_identity(installed, wanted, present):
    from app.llm.ollama import _has_model

    assert _has_model(installed, wanted) is present


# --- Choosing a backend ----------------------------------------------------------------------


def settings_with(**overrides):
    from app.core.config import Settings

    return Settings(**overrides)


def test_the_stub_is_chosen_when_the_configuration_asks_for_it():
    config = settings_with(LLM_BACKEND="stub")
    assert isinstance(choose_backend(config, ModelPolicy("m", "e", {})), StubBackend)


def test_asking_for_ollama_gets_ollama_whether_or_not_it_is_running():
    config = settings_with(LLM_BACKEND="ollama", OLLAMA_URL="http://127.0.0.1:1")
    backend = choose_backend(config, ModelPolicy("m", "e", {}))
    assert isinstance(backend, OllamaBackend), "an experiment must fail loudly, not quietly stub"


def test_auto_falls_back_to_the_stub_when_no_model_is_installed(caplog):
    # Port 1 is not Ollama on any machine, so this is the no-model-installed case.
    config = settings_with(LLM_BACKEND="auto", OLLAMA_URL="http://127.0.0.1:1")
    backend = choose_backend(config, ModelPolicy("m", "e", {}))
    assert isinstance(backend, StubBackend)
    assert "llm_falling_back_to_stub" in caplog.text


def test_the_built_gateway_carries_the_configured_models_and_policy():
    config = settings_with(
        LLM_BACKEND="stub",
        LLM_MODEL="big",
        LLM_EMBEDDING_MODEL="embed",
        LLM_TASK_MODELS='{"symptom_extraction": "small"}',
    )
    gateway = build_gateway(config)
    assert gateway.models.default == "big" and gateway.models.embedding == "embed"
    assert gateway.models.for_task(Task.SYMPTOM_EXTRACTION) == "small"


def test_a_task_model_override_for_an_unknown_task_is_refused_at_startup():
    with pytest.raises(ValueError, match="unknown tasks"):
        settings_with(LLM_TASK_MODELS='{"not_a_task": "small"}')


def test_an_unknown_backend_name_is_refused_at_startup():
    with pytest.raises(ValueError, match="auto, ollama, stub"):
        settings_with(LLM_BACKEND="openai")


# --- The request vocabulary -------------------------------------------------------------------


def test_a_generation_must_have_something_to_say():
    with pytest.raises(ValueError, match="at least one message"):
        Generation(task=Task.DIAGNOSTIC, messages=())


def test_a_generation_is_reproducible_by_default():
    request = Generation(task=Task.DIAGNOSTIC, messages=(Message("user", "hello"),))
    assert request.temperature == 0.0 and request.seed == 20


def test_the_prompt_reads_as_the_conversation_it_was():
    request = Generation(
        task=Task.DIAGNOSTIC,
        messages=(Message("system", "be careful"), Message("user", "fever")),
    )
    assert request.prompt == "[system] be careful\n\n[user] fever"


def test_vectors_must_all_be_the_width_they_claim():
    with pytest.raises(ValueError, match="number of dimensions"):
        Vectors(vectors=((0.1, 0.2),), model="m", backend="b", dimensions=3, duration_ms=1.0)


# --- The status endpoint ------------------------------------------------------------------


def test_the_clinic_can_ask_whether_a_model_is_answering(client, make_token):
    response = client.get("/api/v1/assistant/status", headers={"Authorization": f"Bearer {make_token(['doctor'])}"})
    assert response.status_code == 200
    body = response.json()
    # Tests run with no model installed, which is exactly the state a screen has to be able to see.
    assert body["available"] is False and body["backend"] == "stub"
    assert "fixed templates" in body["notice"]
    assert body["default_model"] and body["embedding_model"]


def test_status_needs_a_signed_in_user(client):
    assert client.get("/api/v1/assistant/status").status_code == 401


def test_only_clinic_administrators_see_how_the_assistant_has_been_behaving(client, make_token, session_factory):
    recorder = DatabaseRecorder(session_factory)
    task = _unwritten_task()
    ask(StubBackend(), recorder=recorder).ask(task, [Message("user", "fever")], Extraction)

    doctor = client.get("/api/v1/assistant/status", headers={"Authorization": f"Bearer {make_token(['doctor'])}"})
    assert doctor.json()["recent"] == []

    admin = client.get("/api/v1/assistant/status", headers={"Authorization": f"Bearer {make_token(['clinic_admin'])}"})
    [stats] = admin.json()["recent"]
    assert stats["task"] == task.value and stats["calls"] == 1 and stats["stubbed"] == 1

"""The model gateway: one way in, for every language-model call in CareSentinel.

Features do not choose a model, build a prompt body, parse an answer or decide what to do when
nothing is listening. They ask the gateway, and the gateway:

- picks the backend — a local Ollama, or the stub when no model is installed;
- picks the model for the task, so two models can be compared by changing configuration, not code;
- asks for a *typed* answer: the caller gives a Pydantic model, which becomes the JSON Schema that
  constrains decoding and then validates what comes back;
- repairs once. A model that answers with prose around its JSON, or with a field missing, is told
  precisely what was wrong and asked again. Twice is enough: a third attempt costs seconds of a
  clinician's time to buy a little more of the same;
- times every call and writes a redacted record of it, whether it worked or not.

What the gateway does not do is hide failure. If no model answers, callers get an exception that
says which kind of failure it was, and the feature decides whether to degrade or to stop. Silence
dressed up as an answer is the one outcome a clinical system cannot have.
"""

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from time import perf_counter
from typing import TYPE_CHECKING, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.redaction import Redactor
from app.llm.stub import StubBackend
from app.llm.types import (
    CallRecord,
    Completion,
    Embedding,
    Generation,
    Health,
    LlmError,
    LlmInvalidOutput,
    Message,
    Task,
    Vectors,
)

if TYPE_CHECKING:
    from app.core.config import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

#: Attempts per call, including the first. One repair, then give up.
DEFAULT_ATTEMPTS = 2


class Backend(Protocol):
    """What the gateway needs from whatever answers its calls."""

    # Read-only: a backend's identity is fixed when it is built, and the real one is frozen.
    @property
    def name(self) -> str: ...

    def health(self) -> Health: ...

    def generate(self, request: Generation) -> Completion: ...

    def embed(self, request: Embedding) -> Vectors: ...


class Recorder(Protocol):
    """Where the record of a call goes. Implementations must not raise: see `Gateway.record`."""

    def record(self, record: CallRecord) -> None: ...


@dataclass(frozen=True, slots=True)
class LoggingRecorder:
    """Writes call records to the application log. The default, and enough for development."""

    def record(self, record: CallRecord) -> None:
        logger.info(
            "llm_call",
            extra={
                "task": record.task.value,
                "model": record.model,
                "backend": record.backend,
                "succeeded": record.succeeded,
                "duration_ms": round(record.duration_ms, 1),
                "attempts": record.attempts,
                "error_code": record.error_code,
            },
        )


@dataclass(frozen=True, slots=True)
class Answer[T: BaseModel]:
    """A validated answer, and the evidence of where it came from."""

    value: T
    completion: Completion

    @property
    def is_real(self) -> bool:
        """Did a language model write this, or the offline fallback?"""
        return self.completion.is_real


@dataclass(frozen=True, slots=True)
class Gateway:
    """One configured way to reach a model.

    `redactor` is applied to everything written to the call record, never to what is sent: the
    model needs the clinical detail to answer, the log does not need the patient to be debugged.
    A caller holding a patient's record passes `for_patient` instead, with `Gateway.about`.
    """

    backend: Backend
    models: "ModelPolicy"
    recorder: Recorder
    redactor: Redactor = Redactor()
    attempts: int = DEFAULT_ATTEMPTS
    # Keep the prompt and the answer in the call record, redacted. Worth having while building and
    # while running the experiments; a deployment that would rather keep nothing turns it off.
    keep_text: bool = True

    def about(self, *identifying: str | None) -> "Gateway":
        """This gateway, redacting the given names from anything it writes down."""
        return replace(self, redactor=Redactor.for_patient(*identifying))

    def health(self) -> Health:
        return self.backend.health()

    def ask(
        self,
        task: Task,
        messages: Sequence[Message],
        spec: type[T],
        *,
        temperature: float = 0.0,
        max_tokens: int = 800,
        model: str | None = None,
    ) -> Answer[T]:
        """Ask for an answer of a given shape, and get one or an exception.

        `spec` is a Pydantic model: its JSON Schema constrains the model's decoding, and the
        answer is validated against it before any caller sees it. A model that cannot produce a
        valid answer in `attempts` tries raises `LlmInvalidOutput`, which is the honest outcome.
        """
        request = Generation(
            task=task,
            messages=tuple(messages),
            schema=spec.model_json_schema(),
            temperature=temperature,
            max_tokens=max_tokens,
            model=model or self.models.for_task(task),
        )
        return self._attempt(request, spec)

    def generate(
        self,
        task: Task,
        messages: Sequence[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 800,
        model: str | None = None,
    ) -> Completion:
        """Ask for free text, for the few places where there is nothing to validate."""
        request = Generation(
            task=task,
            messages=tuple(messages),
            temperature=temperature,
            max_tokens=max_tokens,
            model=model or self.models.for_task(task),
        )
        started = _clock()
        try:
            completion = self.backend.generate(request)
        except LlmError as error:
            self._failed(request, error, _elapsed(started), attempts=1)
            raise
        self._succeeded(request, completion)
        return completion

    def embed(self, texts: Sequence[str], *, model: str | None = None) -> Vectors:
        """Vectors for a batch of passages, from the configured embedding model."""
        request = Embedding(texts=tuple(texts), model=model or self.models.embedding)
        started = _clock()
        try:
            vectors = self.backend.embed(request)
        except LlmError as error:
            self._failed(
                Generation(task=Task.DIAGNOSTIC, messages=(Message("user", f"embed {len(texts)} texts"),)),
                error,
                _elapsed(started),
                attempts=1,
            )
            raise
        return vectors

    def _attempt(self, request: Generation, spec: type[T]) -> Answer[T]:
        """Call, validate, and on invalid output say what was wrong and call once more."""
        started = _clock()
        attempt = 0
        last: LlmInvalidOutput | None = None
        current = request
        while attempt < self.attempts:
            attempt += 1
            try:
                completion = self.backend.generate(current)
                value = _parse(completion.text, spec)
            except LlmInvalidOutput as error:
                last = error
                logger.warning(
                    "llm_invalid_output",
                    extra={"task": request.task.value, "attempt": attempt, "reason": str(error)},
                )
                current = request.with_messages([*request.messages, *_repair(error)])
                continue
            except LlmError as error:
                self._failed(request, error, _elapsed(started), attempts=attempt)
                raise
            whole = replace(completion, attempts=attempt) if attempt > 1 else completion
            self._succeeded(request, whole)
            return Answer(value=value, completion=whole)
        failure = last or LlmInvalidOutput("no valid answer")
        self._failed(request, failure, _elapsed(started), attempts=attempt, text=failure.text)
        raise failure

    def _succeeded(self, request: Generation, completion: Completion) -> None:
        self.record(
            CallRecord(
                task=request.task,
                model=completion.model,
                backend=completion.backend,
                succeeded=True,
                duration_ms=completion.duration_ms,
                attempts=completion.attempts,
                prompt_redacted=self.redactor(request.prompt) if self.keep_text else "",
                output_redacted=self.redactor(completion.text) if self.keep_text else "",
                prompt_tokens=completion.prompt_tokens,
                completion_tokens=completion.completion_tokens,
                metadata={"truncated": completion.truncated},
            )
        )

    def _failed(
        self, request: Generation, error: LlmError, duration_ms: float, *, attempts: int, text: str = ""
    ) -> None:
        self.record(
            CallRecord(
                task=request.task,
                model=request.model or self.models.default,
                backend=self.backend.name,
                succeeded=False,
                duration_ms=duration_ms,
                attempts=attempts,
                prompt_redacted=self.redactor(request.prompt) if self.keep_text else "",
                output_redacted=self.redactor(text) if self.keep_text else "",
                error_code=error.code,
                error_detail=self.redactor(str(error)),
            )
        )

    def record(self, record: CallRecord) -> None:
        """Write one call record, never failing the call because the record could not be written.

        A clinician does not lose an answer because the audit row would not insert. The lost
        record is logged, loudly, since silently losing evidence is the worse failure of the two.
        """
        try:
            self.recorder.record(record)
        except Exception:  # noqa: BLE001 - recording must not break the call it describes
            logger.exception("llm_call_not_recorded", extra={"task": record.task.value})


@dataclass(frozen=True, slots=True)
class ModelPolicy:
    """Which model answers which task.

    One default, plus overrides per task: a small model is enough to pull symptoms out of a
    sentence, while explaining a triage decision wants the largest one that still answers in
    reasonable time. The experiments vary this to compare models.
    """

    default: str
    embedding: str
    per_task: dict[str, str]

    def for_task(self, task: Task) -> str:
        return self.per_task.get(task.value, self.default)


def _parse[T: BaseModel](text: str, spec: type[T]) -> T:
    """Validate one answer, failing with a message a model can act on."""
    payload = _json_object(text)
    try:
        return spec.model_validate(payload)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}" for issue in error.errors()
        )
        raise LlmInvalidOutput(f"the answer does not fit the required shape ({problems})", text=text) from error


# A JSON object at the end of a reply, after prose or inside a ```json fence. Models that have not
# been constrained to a schema do this constantly, and the object is usually right.
_FENCED = re.compile(r"```(?:json)?\s*(?P<body>\{.*\})\s*```", re.DOTALL)


def _json_object(text: str) -> object:
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    if (fenced := _FENCED.search(stripped)) is not None:
        try:
            return json.loads(fenced.group("body"))
        except json.JSONDecodeError:
            pass
    start, end = stripped.find("{"), stripped.rfind("}")
    if 0 <= start < end:
        try:
            return json.loads(stripped[start : end + 1])
        except json.JSONDecodeError:
            pass
    raise LlmInvalidOutput("the answer is not JSON", text=text)


def _repair(error: LlmInvalidOutput) -> tuple[Message, ...]:
    """What to say to a model that answered in the wrong shape.

    Its own answer goes back to it: a model shown what it wrote usually fixes it, where a model
    told only the rule repeats itself.
    """
    return (
        Message("assistant", error.text[:2000] or "(empty)"),
        Message(
            "user",
            f"That answer could not be used: {error}. "
            "Answer again with JSON only, matching the required schema exactly. "
            "No explanation, no code fence, no text outside the JSON object.",
        ),
    )


def _clock() -> float:
    return perf_counter()


def _elapsed(started: float) -> float:
    return (_clock() - started) * 1000


def build_gateway(settings: "Settings | None" = None, recorder: Recorder | None = None) -> Gateway:
    """The gateway the application runs with, built from settings.

    `LLM_BACKEND` chooses: `ollama` insists on a model and fails loudly without one, `stub` never
    uses one, and `auto` — the default — asks Ollama once and falls back to the stub when it is
    not there. `auto` is what makes the project runnable on a machine with nothing installed, and
    `ollama` is what an experiment sets, so that a missing model cannot quietly become a stub
    answer in a results table.
    """
    from app.core.config import get_settings

    config = settings if settings is not None else get_settings()
    policy = ModelPolicy(
        default=config.LLM_MODEL,
        embedding=config.LLM_EMBEDDING_MODEL,
        per_task=dict(config.LLM_TASK_MODELS),
    )
    return Gateway(
        backend=choose_backend(config, policy),
        models=policy,
        recorder=recorder or LoggingRecorder(),
        keep_text=config.LLM_LOG_TEXT,
    )


def choose_backend(config: "Settings", policy: ModelPolicy) -> Backend:
    """The backend `LLM_BACKEND` asks for, or the stub when `auto` finds no model."""
    choice = config.LLM_BACKEND.lower()
    if choice == "stub":
        return StubBackend()

    from app.llm.ollama import OllamaBackend

    ollama = OllamaBackend(
        base_url=config.OLLAMA_URL,
        model=policy.default,
        embedding_model=policy.embedding,
        timeout_seconds=config.LLM_TIMEOUT_SECONDS,
    )
    if choice != "auto":
        return ollama
    health = ollama.health()
    if health.reachable and not health.missing:
        return ollama
    logger.warning(
        "llm_falling_back_to_stub",
        extra={"reachable": health.reachable, "missing": list(health.missing), "detail": health.detail},
    )
    return StubBackend()


@lru_cache
def get_gateway() -> Gateway:
    """The process-wide gateway.

    Cached because `auto` asks Ollama whether it is there, and that question should be asked at
    startup rather than on every request. Tests and scripts build their own with `build_gateway`
    or construct `Gateway` directly.
    """
    return build_gateway()

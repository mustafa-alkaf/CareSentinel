"""The vocabulary every part of CareSentinel uses to talk to a language model.

Nothing here knows about Ollama, about HTTP or about the stub. A feature asks for a
`Generation` or an `Embedding` and is handed a `Completion` or a `Vectors`; which model answered,
and whether a model answered at all, is the gateway's business and is recorded in the result.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Literal, Self

Role = Literal["system", "user", "assistant"]


class Task(StrEnum):
    """What a call is for.

    Every call names its task. The task chooses the prompt, decides which model answers it, keys
    the stub's offline answers, and groups the latency and failure figures that the experiments
    report, so a task is not free-form text.
    """

    SYMPTOM_EXTRACTION = "symptom_extraction"
    INTERVIEW_QUESTION = "interview_question"
    TRIAGE_EXPLANATION = "triage_explanation"
    PRE_VISIT_SUMMARY = "pre_visit_summary"
    COPILOT_ANSWER = "copilot_answer"
    SCRIBE_NOTE = "scribe_note"
    KNOWLEDGE_ANSWER = "knowledge_answer"
    # Not a feature: the health check, and the fixed question the gateway self-tests with.
    DIAGNOSTIC = "diagnostic"


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class Generation:
    """One request for generated text.

    `schema` is a JSON Schema the answer must satisfy. Ollama constrains decoding to it, so the
    answer is JSON by construction rather than by asking politely; the gateway validates it again
    regardless, because a constrained decoder still answers the wrong question.

    `seed` and `temperature` are fixed by default: an experiment that cannot be re-run is not
    evidence. A caller that wants variety has to ask for it.
    """

    task: Task
    messages: tuple[Message, ...]
    schema: dict[str, object] | None = None
    temperature: float = 0.0
    seed: int = 20
    max_tokens: int = 800
    # Overrides the model the settings choose for this task; the experiments use it to put two
    # models on the same question.
    model: str | None = None

    def __post_init__(self) -> None:
        if not self.messages:
            raise ValueError("a generation needs at least one message")
        if not 0.0 <= self.temperature <= 2.0:
            raise ValueError("temperature must be between 0 and 2")
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be positive")

    @property
    def prompt(self) -> str:
        """The whole conversation as one string, for logging and for hashing."""
        return "\n\n".join(f"[{message.role}] {message.content}" for message in self.messages)

    def with_messages(self, messages: Sequence[Message]) -> Self:
        return replace(self, messages=tuple(messages))


@dataclass(frozen=True, slots=True)
class Completion:
    """What came back, and from whom.

    `backend` is part of the answer rather than a detail of how it was fetched: a stub answer must
    never be mistaken for a model's, in a log, in an experiment table or on a screen.
    """

    text: str
    model: str
    backend: str
    duration_ms: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    truncated: bool = False
    # How many attempts it took, including the one that succeeded.
    attempts: int = 1

    @property
    def is_real(self) -> bool:
        """Did a language model write this?"""
        return self.backend != "stub"


@dataclass(frozen=True, slots=True)
class Embedding:
    """One request for vectors. Texts are embedded together so a store can index in batches."""

    texts: tuple[str, ...]
    model: str | None = None

    def __post_init__(self) -> None:
        if not self.texts:
            raise ValueError("an embedding request needs at least one text")


@dataclass(frozen=True, slots=True)
class Vectors:
    vectors: tuple[tuple[float, ...], ...]
    model: str
    backend: str
    dimensions: int
    duration_ms: float

    def __post_init__(self) -> None:
        for vector in self.vectors:
            if len(vector) != self.dimensions:
                raise ValueError("every vector must have the stated number of dimensions")


@dataclass(frozen=True, slots=True)
class Health:
    """Whether the gateway can answer at all, and what it would answer with."""

    backend: str
    reachable: bool
    models: tuple[str, ...] = ()
    detail: str = ""
    # Models a task is configured to use that the backend does not have installed.
    missing: tuple[str, ...] = ()


class LlmError(RuntimeError):
    """Base class for every failure the gateway reports.

    Each carries `code`, which goes into the call log, so failures can be counted by kind.
    """

    code = "llm_error"


class LlmUnavailable(LlmError):
    """No model could be reached: nothing is running, or the host refused the connection."""

    code = "llm_unavailable"


class LlmTimeout(LlmError):
    """The model did not answer within the configured time."""

    code = "llm_timeout"


class LlmInvalidOutput(LlmError):
    """The model answered, but not in the shape the caller requires."""

    code = "llm_invalid_output"

    def __init__(self, message: str, *, text: str = "") -> None:
        super().__init__(message)
        # The offending answer, kept for the log and for the repair attempt.
        self.text = text


class LlmModelMissing(LlmError):
    """The backend is running but does not have the requested model."""

    code = "llm_model_missing"


@dataclass(frozen=True, slots=True)
class CallRecord:
    """One row of evidence that a call happened, written whether it succeeded or not.

    The prompt and the answer are redacted before they reach this record: see
    `app.llm.redaction`. Nothing here may identify a patient.
    """

    task: Task
    model: str
    backend: str
    succeeded: bool
    duration_ms: float
    attempts: int = 1
    prompt_redacted: str = ""
    output_redacted: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    error_code: str | None = None
    error_detail: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)

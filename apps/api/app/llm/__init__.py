"""The model gateway: every language-model call in CareSentinel goes through here.

- `types`: the request and answer vocabulary, the tasks, and the failures.
- `gateway`: picking a backend and a model, asking for a typed answer, repairing, logging.
- `ollama`: the local backend, the only code that speaks to a model.
- `stub`: deterministic answers for when no model is installed, labelled as such.
- `redaction`: what identifiers are removed before a call is written down.
- `recording`: the database log, and the figures read back from it.
"""

from app.llm.gateway import Answer, Gateway, LoggingRecorder, ModelPolicy, Recorder, build_gateway, get_gateway
from app.llm.redaction import Redactor, age_band, redact
from app.llm.stub import StubBackend
from app.llm.types import (
    CallRecord,
    Completion,
    Embedding,
    Generation,
    Health,
    LlmError,
    LlmInvalidOutput,
    LlmModelMissing,
    LlmTimeout,
    LlmUnavailable,
    Message,
    Task,
    Vectors,
)

__all__ = [
    "Answer",
    "CallRecord",
    "Completion",
    "Embedding",
    "Gateway",
    "Generation",
    "Health",
    "LlmError",
    "LlmInvalidOutput",
    "LlmModelMissing",
    "LlmTimeout",
    "LlmUnavailable",
    "LoggingRecorder",
    "Message",
    "ModelPolicy",
    "Recorder",
    "Redactor",
    "StubBackend",
    "Task",
    "Vectors",
    "age_band",
    "build_gateway",
    "get_gateway",
    "redact",
]

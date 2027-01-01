"""The Ollama backend: the only place in CareSentinel that speaks to a language model.

Ollama runs open-weight models locally, which is why it is here: no clinical text, synthetic or
not, leaves the machine, and the whole system keeps working with the network unplugged. The API
used is the documented one — `/api/chat`, `/api/embed`, `/api/tags` — with no client library, so
there is one fewer dependency to keep current and the failure modes are visible.

Two details are worth knowing. Generation is asked for in one shot (`stream: false`), because
every caller here wants a whole structured answer rather than tokens as they arrive. And when a
caller supplies a JSON Schema it is passed as `format`, which constrains decoding: the model
cannot emit a token that would break the schema. That removes most parse failures, but not the
answers that parse and are wrong, so the gateway still validates what comes back.
"""

import json
from dataclasses import dataclass
from time import perf_counter
from typing import Any

import httpx

from app.llm.types import (
    Completion,
    Embedding,
    Generation,
    Health,
    LlmInvalidOutput,
    LlmModelMissing,
    LlmTimeout,
    LlmUnavailable,
    Vectors,
)


@dataclass(frozen=True, slots=True)
class OllamaBackend:
    """A thin, synchronous client for one Ollama host.

    Synchronous on purpose: generation is slow enough that FastAPI's threadpool is the right
    place for it, and a blocking client that is easy to read beats an async one that is not.
    """

    base_url: str
    model: str
    embedding_model: str
    timeout_seconds: float = 120.0
    # Connecting is either immediate or hopeless; it should not spend the generation budget.
    connect_timeout_seconds: float = 2.0
    name: str = "ollama"
    # The tests put a fake Ollama behind this, so that the request this class builds and the
    # answer it accepts are both checked without a model running.
    transport: httpx.BaseTransport | None = None

    @property
    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(self.timeout_seconds, connect=self.connect_timeout_seconds)

    def _client(self, timeout: httpx.Timeout) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=timeout, transport=self.transport)

    def health(self) -> Health:
        try:
            payload = self._get("/api/tags", timeout=httpx.Timeout(5.0, connect=self.connect_timeout_seconds))
        except LlmUnavailable as error:
            return Health(backend=self.name, reachable=False, detail=str(error))
        except LlmTimeout as error:
            return Health(backend=self.name, reachable=False, detail=str(error))
        installed = tuple(sorted(_model_names(payload)))
        wanted = {self.model, self.embedding_model}
        missing = tuple(sorted(name for name in wanted if not _has_model(installed, name)))
        detail = "" if not missing else "Install with: " + "; ".join(f"ollama pull {name}" for name in missing)
        return Health(backend=self.name, reachable=True, models=installed, detail=detail, missing=missing)

    def generate(self, request: Generation) -> Completion:
        model = request.model or self.model
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": message.role, "content": message.content} for message in request.messages],
            "stream": False,
            "options": {
                "temperature": request.temperature,
                "seed": request.seed,
                "num_predict": request.max_tokens,
            },
        }
        if request.schema is not None:
            body["format"] = request.schema
        started = perf_counter()
        payload = self._post("/api/chat", body, model=model)
        duration = (perf_counter() - started) * 1000
        message = payload.get("message")
        text = message.get("content", "") if isinstance(message, dict) else ""
        if not isinstance(text, str) or not text.strip():
            raise LlmInvalidOutput(f"{model} returned an empty answer")
        return Completion(
            text=text,
            model=model,
            backend=self.name,
            duration_ms=duration,
            prompt_tokens=_count(payload.get("prompt_eval_count")),
            completion_tokens=_count(payload.get("eval_count")),
            # Ollama stops at num_predict with done_reason "length": the answer is cut off, and
            # a cut-off answer is usually invalid JSON, so the caller should know which it was.
            truncated=payload.get("done_reason") == "length",
        )

    def embed(self, request: Embedding) -> Vectors:
        model = request.model or self.embedding_model
        started = perf_counter()
        payload = self._post("/api/embed", {"model": model, "input": list(request.texts)}, model=model)
        duration = (perf_counter() - started) * 1000
        raw = payload.get("embeddings")
        if not isinstance(raw, list) or len(raw) != len(request.texts):
            raise LlmInvalidOutput(f"{model} returned {_described(raw)} for {len(request.texts)} texts")
        vectors = tuple(tuple(float(value) for value in vector) for vector in raw)
        dimensions = len(vectors[0])
        if dimensions == 0:
            raise LlmInvalidOutput(f"{model} returned empty vectors")
        return Vectors(vectors=vectors, model=model, backend=self.name, dimensions=dimensions, duration_ms=duration)

    def _get(self, path: str, *, timeout: httpx.Timeout) -> dict[str, Any]:
        try:
            with self._client(timeout) as client:
                response = client.get(path)
                response.raise_for_status()
                return _json(response)
        except httpx.TimeoutException as error:
            raise LlmTimeout(f"{self.base_url} did not answer in time") from error
        except httpx.HTTPError as error:
            raise LlmUnavailable(f"{self.base_url} is not reachable: {error}") from error

    def _post(self, path: str, body: dict[str, Any], *, model: str) -> dict[str, Any]:
        try:
            with self._client(self._timeout) as client:
                response = client.post(path, json=body)
                if response.status_code == httpx.codes.NOT_FOUND:
                    raise LlmModelMissing(f"{model} is not installed; run: ollama pull {model}")
                response.raise_for_status()
                return _json(response)
        except httpx.TimeoutException as error:
            raise LlmTimeout(f"{model} did not answer within {self.timeout_seconds:.0f}s") from error
        except httpx.HTTPStatusError as error:
            raise LlmUnavailable(f"{self.base_url} answered {error.response.status_code}") from error
        except httpx.HTTPError as error:
            raise LlmUnavailable(f"{self.base_url} is not reachable: {error}") from error


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except json.JSONDecodeError as error:
        raise LlmInvalidOutput(f"{response.request.url} did not answer with JSON") from error
    if not isinstance(payload, dict):
        raise LlmInvalidOutput(f"{response.request.url} answered with {_described(payload)}, not an object")
    return payload


def _count(value: object) -> int | None:
    return int(value) if isinstance(value, int) else None


def _described(value: object) -> str:
    return type(value).__name__


def _model_names(payload: dict[str, Any]) -> list[str]:
    models = payload.get("models")
    if not isinstance(models, list):
        return []
    names = []
    for entry in models:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("model")
            if isinstance(name, str):
                names.append(name)
    return names


def _has_model(installed: tuple[str, ...], wanted: str) -> bool:
    """Is `wanted` installed?

    A name with a tag must match exactly: `llama3.1:8b` is not `llama3.1:70b`, and treating them
    as the same would report a model as present and then fail on the first call. A name without
    one matches any tag, which is what `ollama pull llama3.1` leaves behind.
    """
    if wanted in installed:
        return True
    if ":" in wanted:
        return False
    return any(name.split(":", 1)[0] == wanted for name in installed)

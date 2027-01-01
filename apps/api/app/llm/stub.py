"""The backend that answers when no language model is installed.

CareSentinel has to run, be demonstrated and be tested on a machine with no Ollama on it, and CI
has no GPU and no 4 GB of model weights. The stub is how: it answers every call the real backend
would, in the shape the caller requires, deterministically and in microseconds.

It is not a model and never pretends to be one. Three things keep that honest:

- every answer it produces is labelled `backend="stub"`, which travels with the completion into
  the logs, the experiment tables and the screens, and `Completion.is_real` is false;
- what it writes into free text says so, in words, so a stub answer pasted anywhere is
  recognisable out of context;
- the experiments refuse to record a run whose completions are not real, so no stub answer can
  become a result.

Where a feature has a sensible deterministic fallback — a triage explanation assembled from the
rules that fired, say — it registers that with `responder`, and the stub serves it. A fallback is
then a feature of the system rather than a test fixture: with no model installed, CareSentinel
degrades to templates instead of failing.
"""

import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import blake2b
from time import perf_counter

from app.llm.types import Completion, Embedding, Generation, Health, LlmInvalidOutput, Task, Vectors

#: What the stub writes wherever a model would have written prose.
STUB_NOTICE = "Generated without a language model: no local model is installed."

Responder = Callable[[Generation], str]

_RESPONDERS: dict[Task, Responder] = {}

# Deliberately small: these vectors are a lexical fallback, not learned semantics, and 256
# dimensions index and compare fast enough that offline retrieval is usable in a demo.
STUB_DIMENSIONS = 256

_WORD = re.compile(r"[a-z0-9]+")
_STOP_WORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the to was were with".split()
)


def responder(task: Task) -> Callable[[Responder], Responder]:
    """Register the deterministic answer for one task.

    Decorate a function that takes the `Generation` and returns the answer text — JSON, if the
    request carries a schema. One task, one responder: registering twice is a programming error,
    because two fallbacks for the same task means one of them is dead code.
    """

    def register(function: Responder) -> Responder:
        if task in _RESPONDERS:
            raise ValueError(f"task {task.value} already has a stub responder")
        _RESPONDERS[task] = function
        return function

    return register


def registered_tasks() -> frozenset[Task]:
    """The tasks that have a deterministic fallback, rather than a synthesised one."""
    return frozenset(_RESPONDERS)


@dataclass(slots=True)
class StubBackend:
    """Answers generation and embedding requests without a model.

    `calls` records what was asked, in order, which is what makes it a usable test double as well
    as a fallback.
    """

    name: str = "stub"
    calls: list[Generation] = field(default_factory=list)

    def health(self) -> Health:
        return Health(
            backend=self.name,
            reachable=True,
            models=("stub",),
            detail="No language model is installed; deterministic fallback answers are in use.",
        )

    def generate(self, request: Generation) -> Completion:
        started = perf_counter()
        self.calls.append(request)
        answer = _RESPONDERS.get(request.task)
        text = answer(request) if answer else _synthesise(request)
        return Completion(
            text=text,
            model="stub",
            backend=self.name,
            duration_ms=(perf_counter() - started) * 1000,
            prompt_tokens=len(_WORD.findall(request.prompt.lower())),
            completion_tokens=len(_WORD.findall(text.lower())),
        )

    def embed(self, request: Embedding) -> Vectors:
        started = perf_counter()
        return Vectors(
            vectors=tuple(hashed_vector(text) for text in request.texts),
            model="stub",
            backend=self.name,
            dimensions=STUB_DIMENSIONS,
            duration_ms=(perf_counter() - started) * 1000,
        )


def hashed_vector(text: str, dimensions: int = STUB_DIMENSIONS) -> tuple[float, ...]:
    """A deterministic bag-of-words vector: the hashing trick, without a model.

    Words are hashed into buckets and weighted by `1 + log(count)`, then the vector is scaled to
    unit length so a dot product is a cosine. Two passages that share wording come out close and
    two that do not come out far apart, which is enough for retrieval to be worth testing and for
    an offline demo to find the right article. It knows nothing of meaning: "high temperature" and
    "fever" are strangers to it. That is the cost of having no model, and it is the reason the
    retrieval experiment reports the embedding model it used.
    """
    counts: dict[int, float] = {}
    for word in _WORD.findall(text.lower()):
        if word in _STOP_WORDS or len(word) < 2:
            continue
        bucket = int.from_bytes(blake2b(word.encode(), digest_size=4).digest(), "big") % dimensions
        counts[bucket] = counts.get(bucket, 0.0) + 1.0
    weighted = {bucket: 1.0 + math.log(count) for bucket, count in counts.items()}
    norm = math.sqrt(sum(value * value for value in weighted.values()))
    if norm == 0.0:
        # An empty or stop-word-only passage. A zero vector would make every cosine zero, which
        # at least cannot pretend to be a match.
        return tuple([0.0] * dimensions)
    vector = [0.0] * dimensions
    for bucket, value in weighted.items():
        vector[bucket] = value / norm
    return tuple(vector)


def _synthesise(request: Generation) -> str:
    """The answer for a task with no registered fallback: the smallest thing that fits.

    With a schema, that is a valid instance whose every string says where it came from; without
    one, the notice alone. Features are expected to check `Completion.is_real` before showing any
    of it to a clinician.
    """
    if request.schema is None:
        return STUB_NOTICE
    return json.dumps(_instance(request.schema, request.task.value), ensure_ascii=False)


def _instance(schema: dict[str, object], seed: str) -> object:
    """A minimal value satisfying one JSON Schema node.

    Only the subset CareSentinel's own schemas use is supported; anything else is a programming
    error rather than something to guess at, because a silently wrong instance would surface as a
    validation failure far from its cause.
    """
    if (const := schema.get("const")) is not None:
        return const
    if isinstance(options := schema.get("enum"), list) and options:
        # Deterministic, but not always the first option: picking index 0 everywhere would hide a
        # caller that reads an enum it never handles.
        index = int.from_bytes(blake2b(seed.encode(), digest_size=2).digest(), "big") % len(options)
        return options[index]
    match schema.get("type"):
        case "object":
            properties = schema.get("properties")
            properties = properties if isinstance(properties, dict) else {}
            required = schema.get("required")
            required = [str(name) for name in required] if isinstance(required, list) else list(properties)
            return {
                name: _instance(properties[name], f"{seed}.{name}") if isinstance(properties.get(name), dict) else None
                for name in required
                if name in properties
            }
        case "array":
            items = schema.get("items")
            minimum = schema.get("minItems")
            count = int(minimum) if isinstance(minimum, int) else 0
            if count == 0 or not isinstance(items, dict):
                return []
            return [_instance(items, f"{seed}[{i}]") for i in range(count)]
        case "string":
            return STUB_NOTICE
        case "integer":
            floor = schema.get("minimum")
            return int(floor) if isinstance(floor, int | float) else 0
        case "number":
            floor = schema.get("minimum")
            return float(floor) if isinstance(floor, int | float) else 0.0
        case "boolean":
            return False
        case "null":
            return None
    raise LlmInvalidOutput(f"the stub cannot synthesise a value for schema node {schema!r}")

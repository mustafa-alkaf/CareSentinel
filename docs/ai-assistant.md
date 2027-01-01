# The AI assistant

CareSentinel's AI features run on open models on the machine in front of you. Nothing clinical is
sent anywhere. This page describes the gateway every one of those features calls, how to install a
model, and what happens when none is installed.

The reasoning behind the design is in
[ADR 0014](adr/0014-every-model-call-goes-through-one-gateway.md); the commitment to local models
is [ADR 0004](adr/0004-local-open-models-only.md).

## Running it with a model

```bash
# Install Ollama (https://ollama.com), then pull the two models the assistant uses:
ollama pull llama3.1:8b         # generation: interviews, summaries, explanations
ollama pull nomic-embed-text    # embeddings: retrieval over the knowledge base
```

Nothing else is required: with Ollama running, the API finds it at `http://localhost:11434` and
uses it. `GET /api/v1/assistant/status` reports what it found.

On this project's reference machine — an Apple M3 with 16 GB — `llama3.1:8b` answers a structured
request in a few seconds and leaves room for Postgres, Keycloak and a browser. A larger model fits
but thrashes once the rest of the stack is running.

## Running it with no model at all

`LLM_BACKEND=auto`, the default, asks Ollama once at startup whether it is there. If it is not, or
the configured models are not pulled, the assistant keeps working from a **stub** backend that
answers deterministically and says so:

- every answer is labelled `backend="stub"`, and `Completion.is_real` is false;
- free text says in words that no model wrote it;
- embeddings are the hashing trick — a bag of words scaled to unit length — so retrieval still
  finds passages that share wording, and the retrieval code is testable without a model.

This is what CI runs, what the tests run against, and what a fresh clone runs until somebody
installs Ollama. It is also why the AI screens all show where an answer came from.

| `LLM_BACKEND` | Behaviour |
|---|---|
| `auto` (default) | Ollama when it is installed and has the models; the stub otherwise. |
| `ollama` | Ollama only. A missing model is an error. **What the experiments set.** |
| `stub` | Never calls a model. |

## What a call goes through

1. A feature asks the gateway for an answer of a given shape — a Pydantic model.
2. The gateway picks the model for that **task** (`LLM_MODEL`, or a per-task override in
   `LLM_TASK_MODELS`), and sends the Pydantic model's JSON Schema to Ollama as `format`, which
   constrains decoding: the model cannot emit a token that would break the schema.
3. The answer is validated against the same schema. An answer that does not fit goes back to the
   model with its own text and what was wrong with it, once. A second failure raises.
4. The call is recorded in `llm_calls` — task, model, backend, duration, attempts, tokens, failure
   kind, and the prompt and answer **redacted** — whether it succeeded or not.

### Tasks

| Task | What it is for |
|---|---|
| `symptom_extraction` | Structured symptoms out of what a patient typed. |
| `interview_question` | The next question to ask in the adaptive interview. |
| `triage_explanation` | The triage result in plain language, with citations. |
| `pre_visit_summary` | The one-screen summary a doctor reads before calling a patient in. |
| `copilot_answer` | Questions over the knowledge base and the patient's own record. |
| `scribe_note` | A SOAP note drafted from dictation or rough notes. |
| `knowledge_answer` | Answers over the knowledge base alone, as E2 measures them. |
| `diagnostic` | The gateway's own health check. Not a feature. |

A task is not free-form text: it chooses the prompt, chooses the model, keys the stub's offline
answers, and groups the figures the experiments report. `LLM_TASK_MODELS` naming a task that does
not exist is refused at startup.

## What is written down, and what is not

Every call is logged, because without the prompt, the answer and the latency there is nothing to
evaluate or debug. A prompt about a patient contains the patient, so what is logged is not what was
sent:

- **Patterned identifiers** — e-mail addresses, record numbers (`CS-XXXX-XXXX`), UUIDs, telephone
  numbers, full dates, URLs — are removed by their shape, wherever they appear, including in text
  the patient typed.
- **Names** have no shape, so the caller passes them in: it fetched the record, so it knows them.
  A clinical word used as a name (a patient called "Fever") is left alone rather than blinding
  every log.
- A year, a month and a measurement all survive: `Fever 39.2C for 3 days, SpO2 94% on air, NEWS2 7`
  is logged exactly as written, because that is the part worth keeping.

Redaction applies to the log, never to the prompt. The model is sent what it needs to answer.

`LLM_LOG_TEXT=false` keeps the timings and drops the text entirely.

## Configuration

| Setting | Default | Meaning |
|---|---|---|
| `LLM_BACKEND` | `auto` | `auto`, `ollama` or `stub`, as above. |
| `OLLAMA_URL` | `http://localhost:11434` | In Docker: `http://host.docker.internal:11434`, since Ollama runs on the host to reach the GPU. |
| `LLM_MODEL` | `llama3.1:8b` | The default generation model. |
| `LLM_EMBEDDING_MODEL` | `nomic-embed-text` | The embedding model. |
| `LLM_TASK_MODELS` | `{}` | Per-task overrides, as JSON. |
| `LLM_TIMEOUT_SECONDS` | `120` | How long one generation may take. |
| `LLM_LOG_TEXT` | `true` | Keep the redacted prompt and answer in the call log. |

## Where it is in the code

| Path | What it holds |
|---|---|
| [`app/llm/types.py`](../apps/api/app/llm/types.py) | The request and answer vocabulary, the tasks, the failure kinds. |
| [`app/llm/gateway.py`](../apps/api/app/llm/gateway.py) | Backend and model selection, typed answers, repair, recording. |
| [`app/llm/ollama.py`](../apps/api/app/llm/ollama.py) | The local backend. The only code that speaks to a model. |
| [`app/llm/stub.py`](../apps/api/app/llm/stub.py) | Deterministic offline answers and embeddings. |
| [`app/llm/redaction.py`](../apps/api/app/llm/redaction.py) | What is removed before anything is written down. |
| [`app/llm/recording.py`](../apps/api/app/llm/recording.py) | The `llm_calls` log and the figures read back from it. |

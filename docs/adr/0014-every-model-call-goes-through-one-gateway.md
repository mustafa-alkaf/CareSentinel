# 0014: Every language-model call goes through one gateway, and an answer says where it came from

**Status:** Accepted (Phase 3)

## Context
Phase 3 adds six features that call a language model: the symptom interview, the triage explanation, the pre-visit summary, the clinician copilot, the scribe, and answers over the knowledge base. Written independently, each would pick its own model, build its own HTTP request, parse its own answer, and fail in its own way. The thesis would then have no single place to measure latency, no comparable record of what was asked, and no way to swap one model for another without editing six features.

Three constraints shape this more than tidiness does.

**Nothing may leave the machine.** [ADR 0004](0004-local-open-models-only.md) commits the project to local open models. A gateway is where that commitment is enforced and where it can be checked: one module makes network calls, to one host, and the tests assert which.

**The project has to run with no model installed.** A 5 GB model is not a reasonable prerequisite for `docker compose up`, CI has neither the GPU nor the download budget, and this machine — an M3 with 16 GB — cannot keep a large model resident while running Postgres, Keycloak and a browser. If the AI features only work on a fully provisioned machine, then most of the time they do not work at all, including in the tests that are supposed to protect them.

**A clinician must never mistake a template for a model's answer, or a model's answer for a clinician's.** Whatever answers, the answer has to be labelled.

## Decision
- **One gateway**, `app/llm`, is the only code that may call a model. Features ask it for an answer; they do not choose a backend, a model, a timeout or a retry.
- **Answers are typed.** A caller passes a Pydantic model; its JSON Schema is sent to Ollama as `format`, which constrains decoding so the answer cannot break the schema, and the answer is validated against the same model before any caller sees it. The schema is written once and used for both.
- **One repair, then fail.** An answer that is not valid is sent back to the model with its own text and what was wrong with it. A second failure raises, and the feature decides what to do. There is no third attempt: it buys little and costs a clinician seconds.
- **A missing model is not an error to hide.** With `LLM_BACKEND=auto` — the default — the gateway asks Ollama once at startup whether it is running with the configured models, and falls back to a deterministic **stub** backend when it is not. `LLM_BACKEND=ollama` never falls back, which is what the experiments set, so a missing model fails loudly rather than quietly becoming a template answer in a results table.
- **The stub is a feature, not a fixture.** It answers every call in the required shape, deterministically: a schema-derived instance by default, or a written fallback where a feature has registered one. Its answers carry `backend="stub"`, `Completion.is_real` is false, and its free text says in words that no model wrote it. Its embeddings are the hashing trick — a bag of words, scaled to unit length — so offline retrieval finds passages that share wording and the retrieval code can be tested without a model.
- **Every call is recorded**, whether it succeeded or not: the task, the model, the backend, the duration, the attempts, the token counts, the failure kind, and the prompt and answer **redacted**. The log lives in its own table, `llm_calls`, rather than in `inference_logs`, which belongs to the symptom classifier and is shaped for feature counts and a predicted condition.
- **Redaction is by shape and by name.** Patterned identifiers — e-mail addresses, record numbers, UUIDs, telephone numbers, full dates — are removed wherever they appear, including from text a patient typed. Names have no shape, so the caller, which fetched the record, passes them in. What survives is clinical: symptoms, measurements, an age band, the model's reasoning.
- **Redaction is for the log, not the prompt.** The model is sent what it needs to answer. A prompt stripped of its clinical detail would produce a useless answer, which is the wrong way to protect anybody.
- **Writing a record may not break the call it describes.** A recorder that fails is logged, loudly, and the clinician still gets their answer.
- **Models are chosen by configuration, per task.** `LLM_MODEL` sets the default and `LLM_TASK_MODELS` overrides it per task, so comparing two models — E2's central question — is a configuration change rather than a code change. An override naming a task that does not exist is refused at startup.

## Consequences
- Latency, failure rate, token counts and fallback rate are all answerable with one query per task, which is where E2's and E4's figures come from. The assistant's status endpoint already reports them to clinic administrators.
- Every AI screen can ask one question — is a model answering? — and say so. With nothing installed, the clinic still works and says plainly that the assistant is answering from fixed templates.
- The repair step means the features can expect a valid object or an exception, and nothing in between. No feature parses JSON.
- Keeping the prompt in the log is a deliberate risk, mitigated rather than avoided: redaction runs on the way in, the text is clipped, and `LLM_LOG_TEXT=false` turns it off for a deployment that would rather keep nothing. The thesis needs the prompts; a clinic in use might not.
- The stub's answers are plausible in shape and empty in content. That is the point, but it does mean a feature which forgets to check `is_real` would show a clinician a notice where an explanation should be. The experiments refuse to record a run whose completions are not real, so this cannot reach a results table; screens have to be checked by eye.
- Offline embeddings know nothing of meaning: "high temperature" and "fever" are strangers to the hashing trick. Retrieval quality therefore depends on which embedding model answered, and every retrieval result records it.
- The gateway is synchronous, run in FastAPI's threadpool. Generation takes seconds; an async client would complicate every call site to save nothing that matters at this scale.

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

With Ollama running, the API finds it at `http://localhost:11434` and uses it.
`GET /api/v1/assistant/status` reports what it found.

One step does need running after installing, or changing, the embedding model:

```bash
make knowledge          # embed the reference corpus so the assistant can search it
make knowledge-check    # is the stored index still current?
```

An index built by one embedding model cannot be searched with another's vectors, so each is stored
separately and `/assistant/status` reports which one is in place, how many passages it holds, and
whether the reference data has changed since it was built.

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

The record is written in **a transaction of its own**, not the caller's. That is deliberate and was
learned from a bug: a record flushed into the request's transaction is discarded whenever that
transaction is rolled back, which is every request that only reads — so the pre-visit summary, the
copilot, the scribe and the interview were logging nothing at all, and only the triage decision
(which commits for its own reasons) appeared in the log. A call that happened is a fact about the
model, not about whether the work around it succeeded.

It also kept SQLite from deadlocking against itself. A flushed write holds SQLite's single writer
for the rest of the request, and the request ends by writing an audit event from another
connection: the two waited for each other until the busy timeout, and the reply never arrived. The
development and end-to-end databases are SQLite files, so that was a real hang, not a theoretical
one ([`app/db/session.py`](../apps/api/app/db/session.py) turns on write-ahead logging for the
same reason).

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
| [`app/services/interview.py`](../apps/api/app/services/interview.py) | The adaptive symptom interview: reading a complaint, and what to ask next. |
| [`app/services/triage_explanation.py`](../apps/api/app/services/triage_explanation.py) | Putting a decided triage level into plain words, and the gates on doing so. |
| [`app/services/symptom_vocabulary.py`](../apps/api/app/services/symptom_vocabulary.py) | The rules' symptoms and the classifier's columns, merged without being flattened. |
| [`app/services/triage_session.py`](../apps/api/app/services/triage_session.py) | One triage end to end: transcript, rules, classifier, explanation, record. |
| [`app/services/previsit.py`](../apps/api/app/services/previsit.py) | The record as referenced facts, and a note about it that can be checked against them. |
| [`app/services/copilot.py`](../apps/api/app/services/copilot.py) | One question over the corpus and one patient's record, cited from both. |
| [`app/services/scribe.py`](../apps/api/app/services/scribe.py) | Rough notes into a draft SOAP note, and codes looked up rather than trusted. |
| [`app/knowledge/corpus.py`](../apps/api/app/knowledge/corpus.py) | The passages the assistant may answer from, and their citations. |
| [`app/knowledge/index.py`](../apps/api/app/knowledge/index.py) | Embedding the corpus, and hybrid search over it. |
| [`app/db/types.py`](../apps/api/app/db/types.py) | The vector column: pgvector on PostgreSQL, a JSON array on SQLite. |

## Retrieval

`GET /api/v1/assistant/knowledge/search?q=...` is the retrieval step on its own, with no model
writing over the top of it — a clinician can see exactly what the assistant would be given before
trusting what it says about it, and it is what the E2 grounding experiment measures.

Search combines a cosine over the embeddings with BM25 over the words, and reports both scores
separately, the corpus version, and which embedding model found the passages. With no model
installed the vector half is hashed word counts and contributes nothing, so the search is lexical
only and says so. A question the corpus cannot answer returns no passages at all; a question asked
before `make knowledge` has been run answers 503, because an empty result would wrongly say the
corpus has nothing on the subject. [ADR 0015](adr/0015-retrieval-is-hybrid-and-exact.md) records
why retrieval is exact and ranks in the application, and
[docs/knowledge-corpus.md](knowledge-corpus.md) describes what is in the corpus.

## Answering, and what is checked afterwards

`POST /api/v1/assistant/knowledge/ask` answers a reference question from those passages. An answer
is returned **with the passages it cites, or it is not returned** — four gates, each refusing
rather than softening ([ADR 0016](adr/0016-an-answer-is-shown-with-what-it-rests-on.md)):

| Gate | What it refuses | Reason code |
|---|---|---|
| Retrieval | A question no passage matches. No model is called at all. | `not_in_corpus` |
| Shape | An answer that is not a valid `GroundedAnswer`. Repaired once first. | — |
| Citations | An answer citing nothing, or only references it invented. Its text is never shown. | `unsupported` |
| The model's own verdict | The model saying the passages do not contain the answer. | `not_in_passages` |

A model that cannot be reached gives `model_failed`, and the passages come back anyway. So does
every refusal: the reference entries the question *did* match are usually what the clinician
wanted, and throwing them away to show an error would be the wrong trade.

Two things are measured on every answer and enforced on none:

- **Numbers.** Every number in the answer is checked against the cited passages; one that appears
  in none of them is named in the warning a clinician reads. A wrong sentence about ciprofloxacin
  is recoverable; a wrong dose is not. It warns rather than refuses, because "three cautions" does
  not need a digit in a passage.
- **Lexical support**, the share of the answer's own wording found in its cited passages. This
  measures how checkable an answer is, not whether it is right — a faithful paraphrase scores
  lower than a useless copy — so a low score flags the answer for review and never blocks it.

With no model installed the feature degrades instead of disappearing: retrieval still works, so
the closest reference entry is returned, quoted, cited, and labelled in its own text as a
quotation that was matched to the question rather than read against it.

How well any of this works is measured by [E2](e2-grounding.md), which asks 38 questions of the
corpus and reports retrieval and grounding separately, because they fail separately.

## The adaptive symptom interview

`POST /api/v1/assistant/interview` asks the next question, given everything said so far. Send it
with no replies to start; send back what it returns to continue. There is no interview on the
server: each request carries the whole transcript, so an interview is reproducible from its
transcript alone and a half-finished one is never left in a table with somebody's symptoms in it.

The division of labour is the whole design
([ADR 0017](adr/0017-the-model-neither-chooses-nor-words-a-question.md)):

| Decision | Who makes it |
|---|---|
| What to ask next | The red-flag engine's question ordering — urgency first, then part-matched rules, then reach. |
| How the question is worded | The `question` field in `red-flags.yaml`, verbatim. Never paraphrased at runtime. |
| What the opening complaint means | A model, fenced: a name the rules do not declare is dropped and reported. |
| The sentence above the question | A model, checked for a question mark and discarded if it has one. |
| Whether a patient may be asked at all | The `self_reported` flag on the observation, which defaults to no. |

Answers are `yes`, `no` or `unsure`, and `unsure` is an answer rather than a gap: the rule waiting
on it stays undecided and is reported as undecided, and the question is not asked again. Folding it
into "no" would silence a rule on the strength of somebody not knowing.

An interview ends for one of three reasons, and only one of them is a complete history:

| `stop_reason` | What happened | `history_is_complete` |
|---|---|---|
| `emergency` | A rule fired at emergency level. Stop asking; show its advice. | **false** |
| `nothing_left_to_ask` | Every question that could change the answer was asked. | **true** |
| `question_limit` | Ten questions, the cap. Past that, answers stop being careful. | **false** |

That middle column matters more than it looks. Claiming a complete history tells the rules to treat
every unasked symptom as absent, which lets them decide things they could not decide before. An
emergency is the trap: when a rule fires the engine stops proposing questions, so "nothing left to
ask" is true of every emergency and says nothing whatever about the history.

With no model installed the complaint is matched word by word rather than read — strictly, so that
"I feel awful" names nothing — and the reply says so. The questions are unaffected.

### Two vocabularies, read at once

The complaint is read into **both** symptom vocabularies: the forty-odd names the red-flag rules
can reason about, and the 132 columns the classifier was trained on. The difference between them is
kept rather than flattened — a name the rules know can be *asked about*, because there is a
reviewed question for it, while a name only the dataset knows is *recorded and never asked*, since
no rule is waiting on it.

Reading into one half only is what a first version did, and it failed plainly: somebody describing
"itching and a skin rash with nodal skin eruptions" had nothing extracted at all, because none of
those words are red-flag vocabulary, and the classifier was then handed an empty feature vector for
a complaint made almost entirely of *its* vocabulary. It does not abstain when given one — it
names whichever class wins on zeros and calls it certain — so that now counts as an abstention and
the classifier is not called at all. See
[`app/services/symptom_vocabulary.py`](../apps/api/app/services/symptom_vocabulary.py).

## From an interview to a decision

`POST /api/v1/assistant/interview/decide` takes the same transcript the interview returns and turns
it into a triage decision. Three stages run in a fixed order, and the order is the point
([ADR 0013](adr/0013-the-triage-pipeline-fuses-rules-and-model-by-a-written-rule.md)):

1. **The red-flag rules**, which can raise the level and never lower it.
2. **The calibrated classifier**, answering from its whole differential rather than its top guess,
   because the urgency of a differential is set by the worst thing it could plausibly be. It is
   shown only the symptoms it has a column for; the rest are reported as `unmapped_symptoms`,
   since a red flag the classifier never heard about is a gap worth seeing.
3. **The explanation**, which changes nothing.

The level, whether a rule fired, the summary and each fired rule's id, title, level and source are
recorded in `triage_results`. The explanation is not: it is a rendering of that record, and storing
it would invite somebody to read it as the finding.

The classifier's bundle is a build artifact rather than a committed file, so this endpoint answers
503 with "run `make train`" on a machine where it has not been built.

### What an explanation is allowed to say

The passages behind a triage decision are **selected, not searched for**: the rules that fired, the
urgency entry for each condition in the differential, and the description behind it. The decision
names its own sources, so nothing here can be irrelevant. Four things then cost a model its
sentence, and in each case the reviewed wording from the rules is shown instead
([ADR 0018](adr/0018-an-explanation-cannot-change-the-decision-it-explains.md)):

| Gate | What it refuses | `withheld` |
|---|---|---|
| The level | An explanation restating a different level from the one it was given. Compared as a field, not guessed at from the prose. | `disagreed_with_the_decision` |
| Reassurance | "Probably nothing", "wait and see", "manage this at home" — at urgent or emergency only, where none of them can be correct. | `reassured` |
| Dosing | Any dose. No passage behind a triage decision contains one, so it was invented. Thresholds — 7 points, 38.0°C, 92% — are untouched. | `named_a_dose` |
| Citations | An explanation citing nothing it was given. | `unsupported` |

Refusing is cheap here, which is what lets the gates be strict: every red-flag rule carries advice
written for the person it is about, so dropping a model's sentence loses the plain language and
nothing else. That is why the offline path needs no special case — with no model installed the
answer cites nothing, the citation gate drops it, and the reviewed advice is shown.

## The pre-visit summary

`GET /api/v1/patients/{id}/pre-visit` is the thirty seconds before a consultation: the record
grouped — allergies, problem list, current medicines, flagged results, latest observations, recent
visits — and four sentences about it. It needs a care relationship with the patient, like every
other clinical route ([ADR 0008](adr/0008-clinical-access-needs-a-care-relationship.md)).

The grounding is the same discipline as the rest of the assistant over a different source. For a
reference question the sources are passages retrieved from the corpus; for a triage explanation
they are passages the decision names; here they are **rows of this patient's own record**, each
with a reference that resolves — `allergy:<id>`, `result:<id>`, `red_flag:rf-critical-hypoxia`. The
note comes back with the rows it cites, and a client can link to any of them.

Two things differ from [ADR 0016](adr/0016-an-answer-is-shown-with-what-it-rests-on.md), and both
follow from the source being a record rather than a corpus:

- **A number the cited rows do not hold is refused, not flagged.** There is no paraphrase of a
  record that invents a figure, and a dose or a result invented in a note a doctor reads *instead
  of* the chart is the worst failure this system can produce. Small counting numbers are still
  ignored.
- **The facts carry no identifiers.** No name, no date of birth, no record number is assembled
  into a fact in the first place — not redaction after the event. The clinician already knows who
  they are looking at, and the note is about the record rather than the person.

When a gate fires, or no model is installed, the grouped record is returned on its own with the
reason. That is not a degraded summary: it is the record, and it is what the screen shows beside
the note in any case — which is again why the gates can be strict.

## The clinician copilot

`POST /api/v1/patients/{id}/copilot` answers a question about the patient in front of the
clinician, from the corpus **and** that patient's record. The case it exists for needs both halves:
"can she have ciprofloxacin?" is a question about the formulary *and* about this patient's
allergies, and either half alone answers it wrongly in a different way — the formulary half misses
the penicillin allergy, the record half misses that ciprofloxacin is not a penicillin.

Both halves are the same kind of thing to the model: text under a reference that resolves. An
answer cites `drug:ciprofloxacin` beside `allergy:<id>`, and the two come back separately because
they are authoritative for different things — a record row about this patient and nothing else, a
corpus passage about anything general and not about this patient.

Three rules are particular to the copilot:

- **The record half never leaves the care relationship.** The rows come from a patient the caller
  has already been authorised for; nothing here loads a record by id or searches across patients.
- **A number attributed to the record must be in the record.** Where an answer cites any row, an
  unsupported number is refused; where it rests only on the corpus, the same number is flagged,
  because refusing paraphrase there would refuse correct answers.
- **Retrieval finding nothing is not an empty answer.** "What is she allergic to?" retrieves
  nothing and is fully answerable, so an empty corpus half — including a corpus that was never
  embedded — does not stop the question.

With no model installed nothing is written, and the sources the question matched are returned and
labelled. There is no template here: an answer is usually the join of a record row and a corpus
entry, and a template cannot make that join.

## The scribe

`POST /api/v1/encounters/{id}/scribe` turns "cough 3/7, no fever, chest clear, prob viral, fluids
and review if worse" into a draft SOAP note with candidate diagnosis codes. The doctor who owns the
visit can call it while it is open, and **nothing is saved**: saving goes through the ordinary
notes and diagnoses endpoints under their own rules, which is where the append-only record and the
signature live ([ADR 0009](adr/0009-clinical-record-is-append-only.md)). A scribe that saved its
own draft would be a model writing in the record.

Two edges are dangerous here and each has its own gate:

- **The note becomes the record when it is signed.** Every number in the draft must appear in the
  rough notes or in the observations already recorded for this visit, and a draft stating one that
  does not is *discarded* — the doctor would be the one signing it. Organising what they wrote is
  the job; completing it is not.
- **A code goes on a bill.** Every suggested code is looked up in `icd10_codes`, dropped if it is
  absent or is a category heading rather than a diagnosis, and shown with **the table's**
  description rather than the model's wording of it. Dropped codes are named, so a gap in the
  imported release looks like a gap.

With no model installed the notes come back unchanged in `subjective`, labelled as unchanged. That
is deliberate rather than lazy: a word-matcher cannot tell an examination finding from a reported
symptom, and guessing the section would move a finding into a heading a doctor then signs.

Dictation is not built. The plan's local Whisper step would add an audio upload and a second model
to download; the typed path is the same feature without it, and the endpoint takes text either way.

## In the browser

`/symptom-interview` is the interview and the decision, for a patient or for a clinician taking the
history. The transcript lives in the page, not on the server — the API keeps no interview
([`app/schemas/interview.py`](../apps/api/app/schemas/interview.py)) — so leaving the page throws
the answers away instead of leaving a half-finished interview in a table with somebody's symptoms
in it. Reloading starts again, which is the trade being made on purpose.

Three things the screen must show, and does:

- **The question as the rule was reviewed with it.** The wording is not editable and not
  regenerated between turns ([ADR 0017](adr/0017-the-model-neither-chooses-nor-words-a-question.md)),
  and the rules waiting on the answer are named under it.
- **A measurement is measured.** An `observation:` question gets a number field and a "not
  measured" button, never yes/no. A patient signed in as a patient is not offered the clinician
  interview at all, and the API refuses it regardless.
- **Why there is no sentence.** When a model's explanation was thrown out, the reason is shown in
  words — `disagreed_with_the_decision`, `named_a_dose`, `unsupported` and the rest each have a
  sentence in [`labels.ts`](../apps/web/src/features/assistant/labels.ts). An empty space where an
  explanation would be reads as agreement.

Everything grounded is rendered by the same components in
[`components/Grounding.tsx`](../apps/web/src/features/assistant/components/Grounding.tsx): the
warnings, the support figure, the record rows, the reference passages with their citation
sentences, and a provenance line naming the backend, the model and how long it took. With no model
installed that line says `no model installed` rather than nothing.

The other three are in the visit workspace and on the patient's record, behind the same access gate
as the record itself:

| Where | What it does |
|---|---|
| **Before you start** | The pre-visit summary, asked for by a button rather than fetched on sight — it is a model call over somebody's record, and a page that made it on every load would be summarising patients nobody was about to see. The rows it was written from are shown whether or not a note survived its checks. |
| **Ask about this patient** | The copilot. Record rows and reference passages are listed separately and labelled, and an answer resting on the record carries a tag saying so. |
| **Draft from my notes** | The scribe, for the doctor who owns an open visit. The draft goes into *their* note editor only when they press the button, and it fills the sections they have not written — what they typed stays theirs. Saving and signing stay where they were. |

None of the three writes anything. The scribe's hand-over is the one place where assistant output
can reach the record, and it reaches it as an unsaved draft in the doctor's editor, which they then
edit and sign themselves.

# CareSentinel

**An AI-augmented clinic platform with locally-hosted, grounded triage and privacy-preserving population health surveillance.**

CareSentinel connects three things that are usually separate systems:

1. **Clinic platform:** patients, doctors, nurses, receptionists and administrators working in one secure, role-based application.
2. **AI clinical assistant:** symptom interviews, triage, pre-visit summaries and an AI scribe, running entirely on local open models, with a clinician approving every clinical record.
3. **Population health:** de-identified visit data feeding outbreak detection, forecasting and privacy-protected dashboards.

> Research and education project. CareSentinel is **not a medical device** and must not be used to diagnose or treat anyone. All patient data is synthetic.

The full plan, research questions and roadmap are in [docs/project-plan.md](docs/project-plan.md).

## Current status

| Phase | Status |
|---|---|
| 0: Foundation (SSO with roles, audit trail, one-command start, CI, tracing) | Done |
| **1: Clinic core** | **In progress.** Patients, scheduling, the live queue, the clinical record (visits, vitals with NEWS2, notes, ICD-10 diagnoses, allergies, timeline), prescribing with safety checks and laboratory tests are done. Synthetic-population import and FHIR are next. |
| **2: ML rebuild and red-flag rules** | **Done.** Red-flag rule engine, retraining pipeline with a calibration comparison, and the E1 vignette benchmark: the hybrid of rules and model under-triages none of the 41 vignettes, where either alone misses 47–60% of emergencies ([docs/e1-triage.md](docs/e1-triage.md)). |
| **3: AI assistant** | **Done.** The model gateway, the knowledge corpus, retrieval over it, grounded answering, the adaptive symptom interview and the triage decision it feeds are in: every language-model call goes through one place, answers are typed and validated, each call is logged with its identifiers removed, an answer is returned with the passages it cites or not at all, the interview's questions come from the reviewed rules rather than from a model, and an explanation that disagrees with the decision it is explaining is thrown away ([docs/ai-assistant.md](docs/ai-assistant.md)). The pre-visit summary, the record copilot and the consultation scribe are in too, each with the record rows it rests on. The E1 comparison of language-model arms is left until a model is installed. |
| **4: Population health** | **Done.** Presentations become counts that cannot be read back as a person: six reviewable syndrome definitions, matched from symptoms at triage and from ICD-10 codes at a coded visit, written with an age band, a district and a date and nothing else. The analyst reads them back suppressed: a count below the publishable minimum is withheld with its reason, and so is whichever other count would give it away ([docs/surveillance.md](docs/surveillance.md)). Five detectors then read the true counts — C1, C2, C3, a CUSUM and a weekday baseline — and every alarm is kept as the method said it ([docs/surveillance.md](docs/surveillance.md)). E3 measures what each finds, how late, and what suppression costs ([docs/e3-detection.md](docs/e3-detection.md)), the analyst's screens show the series, the withheld counts and the alarms, and a short-range forecast reports the error it has actually made. A map waits on district boundaries the project does not have. |
| **5: Hardening and evaluation** | **In progress.** A [written threat model](docs/threat-model.md) says what is defended, by what, and — at length — what is not. The API's permission table is now read off the application itself, so a route cannot be added without a guard or a written reason, and the authorization matrix is tested by sending a request for every role a route does not admit ([docs/api-surface.md](docs/api-surface.md), [ADR 0022](docs/adr/0022-the-permission-table-is-read-off-the-api-not-written-beside-it.md)). Every screen is audited with axe-core in a browser as the role that uses it: the first run failed on all of them, and what it found and what is still missing is written down in [docs/accessibility.md](docs/accessibility.md). A caller's cost is capped, the API says what it is not with response headers and a content policy, and dependency audits run in CI. E4 then measured the API under load and found two real faults — an endpoint that refit its model twenty times per request, and a connection pool that failed requests instead of queueing them — both now fixed, at 2.7 times the throughput ([docs/e4-load.md](docs/e4-load.md)). E6 measured the condition ranking against DDXPlus's 134,530 held-out patients, which is how three hand-set thresholds stopped being assertions: answering from one symptom is wrong at rank 1 **51% of the time** (so the refusal is earned, not cautious), the two-finding floor is exactly where the score changes sign, and the divergence threshold **never fires at all** and is now labelled an untested guard rather than a tuned parameter ([docs/e6-conditions.md](docs/e6-conditions.md)). E5 is written and ready to run — protocol, ten task scenarios, consent form, facilitator script and the scoring, which refuses to report a study with no participants ([docs/e5-usability.md](docs/e5-usability.md)). Running it needs people. The operational documents are written: a [runbook](docs/runbook.md), a [model card](docs/model-card.md) covering all four things that could be called a model, and a [data card](docs/data-card.md). |
| 6: Write-up | Planned |

What works today:

- **Patients:** staff register and search patients; patients complete their own profile. A record created at reception is linked to the patient's login only when their email is *verified*.
- **Scheduling:** departments, doctors and weekly schedules in the clinic's time zone. Free slots are calculated, and double-booking is impossible, enforced by the database.
- **Appointments:** booking by reception or by patients themselves; check-in, call-in, completion, cancellation and no-show, each allowed only to the right role at the right time.
- **Live queue:** a waiting-room board that updates instantly over WebSockets, urgent patients first, with waiting times and each patient's latest NEWS2 score.
- **Visits:** calling a patient in opens a visit. Nurses record triage vitals, and the **NEWS2** early-warning score (RCP 2017) is calculated and stored. Doctors write structured notes (subjective, objective, assessment, plan) that stay private drafts until signed; signed notes are corrected only by addenda.
- **Diagnoses:** search across the full ICD-10-CM 2027 release (98,403 codes), ranked by code, by how often the clinic uses each code and by a curated primary-care list. Acute diagnoses resolve at the end of the visit; chronic ones build the problem list.
- **Prescribing:** medicines come from a curated formulary. Every prescription is checked on the server for allergies (including cross-reacting classes), interactions, duplicate therapy and drug-specific cautions. A contraindication is refused, a major alert needs a written reason, and every alert is kept with the prescription so override rates can be measured ([ADR 0010](docs/adr/0010-prescribing-checks-run-on-the-server.md)).
- **Laboratory tests:** doctors request panels from a curated catalogue; nurses record the results, which the server flags against the reference range for that patient's sex and age and stores with the range it used. Critical values stand out, unreviewed results sit on a worklist with the worst first, and patients see a result only after a doctor has reviewed it ([ADR 0011](docs/adr/0011-laboratory-results-are-flagged-on-the-server-and-reviewed-before-patients-see-them.md)).
- **Allergies and timeline:** allergies with severity and an allergy banner on every clinical screen, a "no known allergies" review, and one timeline of visits, vitals, notes and diagnoses. Patients see their own signed record under **My health**.
- **Care-team access:** clinicians open only the records of patients they treat. Anyone else must *break the glass* with a written reason; the grant lasts 4 hours and administrators review it ([ADR 0008](docs/adr/0008-clinical-access-needs-a-care-relationship.md)). Nothing clinical is ever deleted: mistakes are marked as entered in error ([ADR 0009](docs/adr/0009-clinical-record-is-append-only.md)).
- **Security:** Keycloak single sign-on with 6 roles, role and ownership checks on every endpoint, and an audit trail recording which user opened which record.
- **Triage that will not quietly under-triage:** red-flag rules decide first and can only escalate; the model answers from its whole differential rather than its top guess, because a likely cold beside a possible heart attack is still a possible heart attack; and when it has no confident answer the pipeline says "be seen in the next few days", never "routine" ([ADR 0013](docs/adr/0013-the-triage-pipeline-fuses-rules-and-model-by-a-written-rule.md)).
- **A retrained symptom model:** `make train` deduplicates the dataset, compares five models under realistic symptom reporting, measures three calibration methods and saves a self-describing bundle with its own metrics and data checksum. The published 100% accuracy for this dataset turns out to be an artefact: see [docs/symptom-model.md](docs/symptom-model.md).
- **Red-flag triage rules:** 47 reviewable rules ([data/triage](data/triage)) run before any model and can only raise urgency. Anything nobody has asked about counts as *unknown*, not absent, so a rule that cannot be decided is reported along with the questions that would decide it, instead of quietly not firing ([ADR 0012](docs/adr/0012-red-flag-rules-run-before-any-model.md)). The visit screen shows the result beside the allergy banner: what fired, with the advice and the guideline behind it, and the questions still to ask.
- **A knowledge corpus with checkable citations:** 286 passages assembled from the clinic's own reference data — the red-flag rules, the formulary, the laboratory catalogue, the condition catalogue, the urgency map and NEWS2 — each naming the file, the version and the entry it came from. Auditing the public dataset first turned up a real defect: its medication column is **shifted by one row** across thirteen conditions, so *Heart attack* is listed with compression stockings and leg elevation, and vertigo with isotretinoin. The legacy application showed that column to users; the corpus excludes it, and `make audit-data` reproduces the finding ([docs/knowledge-corpus.md](docs/knowledge-corpus.md)).
- **An adaptive symptom interview the model does not steer:** somebody describes the problem in their own words, and a short series of questions narrows it down. A model reads the complaint into both symptom vocabularies — what the rules can reason about and what the classifier was trained on — and may add one sentence of acknowledgement; it never chooses a question, never words one, and a sentence containing a question mark is thrown away. The questions, their order and their exact wording come from the reviewed rule file, so an interview is reproducible from its transcript and nothing about it is stored. A patient is never asked for a measurement nobody took, and an interview cut short — at the cap, or by an emergency — says plainly that the history is incomplete rather than letting the rules treat every unasked symptom as absent ([ADR 0017](docs/adr/0017-the-model-neither-chooses-nor-words-a-question.md)).
- **A triage decision an explanation cannot change:** the rules run first and can only raise the level, the calibrated classifier then answers from its whole differential rather than its top guess, and a local model is used at the end for one thing — putting the result into plain words from the passages behind it. It must restate the level it was given in a field of its answer; a different one, a dose, or any form of "probably fine" at urgent or emergency costs it the sentence, and the rule's own reviewed advice is shown instead. The decision is recorded and the words are not ([ADR 0018](docs/adr/0018-an-explanation-cannot-change-the-decision-it-explains.md)).
- **A pre-visit summary whose every claim resolves to a row:** the record grouped for the thirty seconds before a consultation, with four sentences about it. The model is shown the patient's own rows as referenced facts and must cite the ones it used; a number that appears in none of them is refused outright rather than flagged, because there is no paraphrase of a record that invents a figure, and a note is read *instead of* the chart. The facts carry no name, date of birth or record number — they are never assembled into one.
- **A copilot that answers from the reference data and the record at once:** "can she have ciprofloxacin?" is a question about the formulary and about this patient's allergies, and either half alone gets it wrong. Both are given to the model as text under references that resolve, and an answer cites `drug:ciprofloxacin` beside `allergy:<id>`. The record half never leaves the care relationship, and a figure attributed to the record that the record does not hold is refused rather than flagged.
- **A scribe that drafts and never saves:** rough consultation notes become a draft SOAP note with candidate ICD-10 codes, for the doctor to edit and sign through the ordinary endpoints. A draft stating a number that appears in neither the notes nor the observations already recorded is discarded rather than shown, because the doctor would be the one signing it; and every suggested code is looked up in ICD-10-CM, dropped if it is absent or is a category heading, and shown with the table's description rather than the model's wording of it.
- **A model gateway that runs with or without a model:** AI calls go through one interface over local Ollama models. Callers ask for a typed answer, and get one or an exception: the schema constrains the model's decoding and validates the reply, and an answer in the wrong shape is sent back once with what was wrong with it. Every call is logged with its duration and its identifiers stripped by shape and by name. With nothing installed, the assistant answers deterministically and every screen says so, so the project runs on a clean machine and in CI ([ADR 0014](docs/adr/0014-every-model-call-goes-through-one-gateway.md)).
- **Hybrid retrieval with citations:** the corpus is embedded into PostgreSQL with pgvector and searched by cosine similarity and BM25 together, fused by reciprocal rank fusion. Every result names the file, version and entry behind it, reports both scores separately, and says which embedding model found it — and a question the corpus cannot answer returns nothing at all, which is what lets the assistant say it does not know ([ADR 0015](docs/adr/0015-retrieval-is-hybrid-and-exact.md)).

- **A measured retrieval gap, not a claimed one:** E2 asks 38 questions of the corpus — 17 using an entry's own name, 13 deliberately not, and 8 with no answer in the corpus at all. Without an embedding model every question that names an entry finds it within the top five and fewer than half of the paraphrases do, which is what a lexical index is and is not ([docs/e2-grounding.md](docs/e2-grounding.md)). The lab-panel questions it fails exposed a gap in the source data, left unfixed on purpose: patching the corpus so its own benchmark passes would make every other number unreadable.

- **Answers that can be checked, or no answer:** a reference question is answered only from the retrieved passages, and the answer comes back with them. An answer that cites nothing, or only references it invented, is refused and its text is never shown; every number in an answer is checked against the passages it cites and named in a warning if it appears in none of them; and "the reference data does not cover this" is a first-class answer rather than a failure ([ADR 0016](docs/adr/0016-an-answer-is-shown-with-what-it-rests-on.md)).

- **Surveillance that is de-identified where it is written, not where it is read:** finishing a coded visit, or deciding a triage, writes counts against six reviewable syndrome definitions — matched from symptoms before anybody has been seen, and from ICD-10 prefixes once they have. The row carries a date, an age band, a district and the version of the definitions that counted it; there is no patient id, no visit id, no birth date and no address in the table to protect, because none is ever put there. What links the row to the visit is a keyed one-way digest whose only purpose is counting the same visit once ([ADR 0019](docs/adr/0019-a-surveillance-event-carries-no-way-back-to-the-patient.md), [docs/surveillance.md](docs/surveillance.md)).

- **Suppression that happens on publication, not on the data:** counting and publishing are separate functions. Detection and the experiments read the true counts — a baseline fitted to a series full of blanks is measuring the suppression rather than the outbreak — and a pure function takes the small numbers out at the boundary. Zero is published, because a reader who cannot tell "nobody came" from "we are not saying" cannot read the series at all; a count below the minimum is withheld with its reason; and where a total is published with exactly one group missing, the smallest published group goes too, because otherwise the missing one is a subtraction away. That last rule is the one usually left out, and leaving it out suppresses the table while the numbers are still there ([ADR 0020](docs/adr/0020-detection-runs-on-true-counts-and-suppression-happens-on-publication.md)).

- **Five detectors that disagree on purpose:** the CDC's C1, C2 and C3, a one-sided CUSUM and a weekday baseline, reimplemented rather than imported so the exact variant is visible and citable. Each scores every day, not only the days it alarmed on, and reports the count it would have taken to alarm. Each alarm is recorded with its method, parameters, baseline and the time detection ran, and is never revised: detection rate and time to detection are properties of what the system said and when, and a table of current outbreaks would have thrown both away ([ADR 0021](docs/adr/0021-a-signal-is-a-record-of-what-a-method-said.md)). Writing the tests also corrected two assumptions: a seven-day baseline already holds one of each weekday, so a clinic that is always busy on Mondays does not alarm every Monday; and a day before the clinic was recording is not a day on which nobody came, so each stream is read back only as far as it has been recording.

- **A measured price for privacy, and not the one expected:** E3 runs all five detectors over 200 simulated series a scenario, on the true counts and on the published ones. Suppression turns out to cost almost no detection — at most four points — and to roughly **double the false-alarm rate** of every method on a rare syndrome. Zeroing the quiet days flattens the baseline, and a flat baseline has little deviation to divide by, so an ordinary busy Monday starts to look aberrant; the outbreak days are large enough to survive suppression untouched. No detector wins: the weekday baseline finds 96% of a step that C1 catches one time in five, and pays fourteen times the CUSUM's false-alarm rate to do it ([docs/e3-detection.md](docs/e3-detection.md)).

- **An analyst's screen that will not let a blank pass for a zero:** the series is drawn as inline SVG with no charting dependency, and a withheld count appears as a hatched column rather than a missing bar — a zero-height bar would stand for "nobody came" and "we are not saying" alike, which is the one distinction this pillar exists to keep. An alarm is a marker, a label and a table row, never a colour on its own; every number is reachable without the chart; and choosing the interview stream withdraws the district breakdown and says why, instead of offering it and then refusing it. The screens are demonstrated against a generated history that says it is generated.

- **A forecast that reports its own error:** the next week, by Poisson regression on weekday and trend or by plain weekday means, returned with the coverage it *achieved* on held-out weeks beside the coverage it claims — because a forecast shown without its error invites a decimal to be read as a fact. It is what an uneventful continuation looks like, not a prediction that something is coming, and an expected value below the publishable minimum is withheld like any other small count. Writing the tests turned up that the log link buys nothing against a clinic growing linearly: the model is not wrong, its growth curve is.

- **A load test that was allowed to find something:** E4 calls fifteen real endpoints in rotation against a real server, and the first run said the forecast cost a second while nothing else cost a tenth of that. The forecast was not the problem; the accuracy figure beside it was — a rolling-origin backtest refitting the model about twenty times, for every request, to answer a question about the history rather than about the request. Caching it **on the series itself**, so a corrected count cannot be served stale and nothing has to remember to invalidate anything, took the endpoint from 951 ms to 64 ms and the whole system from 117 to 315 requests a second. Pushing four times the load then exhausted the connection pool, which taught the second lesson: a request in flight needs **two** connections, its own and the audit event written while its session is still open. Both fixes are in, and the settings that encode them refuse to start in a combination that would break again ([docs/e4-load.md](docs/e4-load.md), [ADR 0023](docs/adr/0023-a-cached-answer-is-keyed-on-the-data-it-was-computed-from.md)).

- **Baseline symptom check** and the clinical knowledge catalogue from the original project.

## Quick start (no Docker)

One command, nothing to install beyond `make setup`:

```bash
./scripts/run-demo.sh
```

It builds a SQLite clinic full of invented people under `.demo/` (a few minutes, once — it trains the
two symptom models), starts the API and the web app, and opens at
**<http://127.0.0.1:5173/demo.html>**: pick a role and you are signed in as that person. Ctrl-C stops
everything it started; the clinic is kept, so the next run is immediate. `--fresh` rebuilds it.

A real sign-in goes through Keycloak, which needs Docker. This mints the same RS256 tokens the
browser tests use and the API validates them against the same key, so nothing below the login is
faked — but it is development-only, and the key is generated on the machine and trusted nowhere
else. Use `127.0.0.1` rather than `localhost`: a browser session is per origin and the two are
different origins.

## Quick start (Docker)

Prerequisite: [Docker Desktop](https://www.docker.com/products/docker-desktop/), running.

```bash
cp .env.example .env
docker compose up --build
```

The first start takes a few minutes: it builds the images, imports the Keycloak realm, migrates the database and loads the clinical catalogue and the ICD-10-CM codes.

One optional step, once the stack is up: `make knowledge` embeds the reference corpus so the assistant can search it. Without it everything else works and `/assistant/status` reports that nothing is indexed.

| Service | URL |
|---|---|
| Web app | <http://localhost:5173> |
| API docs (Swagger) | <http://localhost:8000/docs> |
| Keycloak admin console | <http://localhost:8080> (user `admin`, password from `.env`) |
| Jaeger tracing (optional) | <http://localhost:16686>, via `make up-observability` |

### Demo accounts (development only)

All demo accounts use the password **`CareSentinel-demo-2026`**. The demo clinic (4 departments, 5 practitioners, 12 fictional patients with past visits, diagnoses, allergies, medicines and test results, and a queue for today on weekdays) loads automatically.

| Username | Role | What to try |
|---|---|---|
| `reception.demo` | Receptionist | **Patients**: register someone, then book them an appointment. **Today's queue**: check patients in. |
| `doctor.demo` | Doctor (Dr Daniel Okafor) | **Today's queue**: Fatima Zahra has a high NEWS2 score. Call her in, write and sign a note, add a diagnosis and complete the visit. Open Tomás García's visit and try prescribing clarithromycin: he takes simvastatin, so it is refused. **Results to review** opens with Ibrahim Bello's critical potassium. Then open Mei Watanabe under **Patients**: she is not your patient, so you must break the glass. |
| `patient.demo` | Patient (Aisha Rahman) | **My health**: problem list, allergies, current medicines, reviewed test results and timeline. **My appointments**: book and cancel. **My profile**. |
| `nurse.demo` | Nurse (Priya Nair) | **Today's queue**: record vitals for a checked-in patient and watch the NEWS2 score appear. A patient's **Laboratory** tab takes samples and records results. |
| `admin.demo` | Clinic admin | **Audit log**: who opened which patient record. **Emergency access**: every break-the-glass grant and its reason. |
| `analyst.demo` | Public health analyst | Governance APIs (the population-health dashboards arrive in Phase 4) |

Open the queue as `doctor.demo` in one browser and `reception.demo` in another (or a private window): checking a patient in updates the doctor's screen instantly.

Set `CLINIC_TIMEZONE` in `.env` (for example `Europe/London` or `Asia/Kolkata`) so schedules match your local time. New visitors can also register, and they become patients automatically.

## Repository layout

```text
apps/api/      FastAPI core API: auth, RBAC, audit, clinical catalogue, assessments (Python 3.12)
apps/web/      React + TypeScript + PrimeReact web app
infra/         Keycloak realm, PostgreSQL init scripts
docs/          Project plan, architecture decision records (docs/adr), workflow notes
data/          Reference data: symptom-disease (baseline training), ICD-10-CM codes, formulary, lab catalogue, red-flag rules, triage vignettes, syndrome definitions
scripts/       Developer scripts (local browser-test runner)
.github/       CI: lint, types, unit, PostgreSQL migration, browser and Docker checks
```

## Development without Docker for the apps

Run only the database and Keycloak in Docker, and the apps locally with hot reload:

```bash
make setup        # create apps/api/.venv and install web dependencies
make api          # starts db + keycloak containers, migrates, runs the API on :8000
make web          # in a second terminal: web app on :5173
```

Load the clinical catalogue once: `cd apps/api && .venv/bin/python -m scripts.seed_database && .venv/bin/python -m scripts.import_symptom_catalog && .venv/bin/python -m scripts.import_icd10`.

## Quality checks

```bash
make lint   # ruff, ruff format, mypy, prettier, eslint, tsc
make test   # API (pytest) and web (vitest) unit tests
make e2e    # Playwright browser tests against a real API (temporary database; no Docker needed)
```

The browser tests sign in as each role without Keycloak: a throwaway key pair is generated for every run, and the API trusts its public half (see [ADR 0007](docs/adr/0007-browser-tests-sign-their-own-tokens.md)). CI runs all of these on every push, plus migrations against real PostgreSQL (upgrade, `alembic check`, downgrade, upgrade), end-to-end browser tests against a live API, and the Docker image builds.

## Security model (summary)

- **Identity:** Keycloak issues short-lived (5-minute) RS256 access tokens through the authorization-code flow with PKCE. The browser keeps tokens in session storage only.
- **API:** every request with a token is validated locally (signature, issuer, audience `caresentinel-api`, expiry). Invalid tokens are always rejected, even on public endpoints. Users are provisioned on first login; roles are re-synchronized from each token.
- **Authorization:** role checks in the API are the security boundary; the UI only hides what a user cannot use. Clinical records also need a care relationship or an audited emergency grant.
- **Audit:** each authenticated request records the user, route template, outcome, IP, user agent and request ID. Query strings are never recorded, because search text can contain health information.

See [docs/adr](docs/adr) for the reasoning behind these choices.

## Models

[docs/symptom-model.md](docs/symptom-model.md) covers the retrained model: why a clean split of this dataset cannot measure anything, how the candidates are compared under degraded symptom reporting, and why calibration had to be measured rather than assumed. [docs/e1-triage.md](docs/e1-triage.md) covers the triage experiment that compares both models, the rules, and the two together. [docs/e2-grounding.md](docs/e2-grounding.md) covers the grounding experiment: whether retrieval finds the passage that answers a question, and whether the answer stays inside it. The recorded runs are in [docs/experiments](docs/experiments).

[docs/knowledge-corpus.md](docs/knowledge-corpus.md) covers what the assistant is allowed to answer from, how a passage is found, and the dataset audit that decided what was left out. [docs/ai-assistant.md](docs/ai-assistant.md) covers the language models: how to install one, what the assistant does when none is installed, and what is written down about each call.

[docs/threat-model.md](docs/threat-model.md) is the threat model: the assets ranked by what losing them would cost, six adversaries with the curious colleague first, a STRIDE pass per trust boundary with the residual risk spelled out for each control, and a section listing what is **not** defended — token revocation, a distributed flood, anybody with database or repository access, transport, backups. Every control it claims names the test that checks it.

[docs/accessibility.md](docs/accessibility.md) covers the accessibility audit: every screen tested with axe-core in a browser as the role that uses it, what the first run found — including that every status colour the component library ships fails WCAG AA for small text — what was done about it, and what is honestly still missing.

[docs/model-card.md](docs/model-card.md) is the model card. It covers the red-flag rules, the symptom classifier and the local language model together, because describing only the classifier would misrepresent what decides anything: the rules catch every emergency in E1 and the better classifier is the worse triager. It also records the calibration trade-off that cost 7 points of accuracy on purpose, and says plainly that no language model has ever run on this machine. [docs/data-card.md](docs/data-card.md) is the data card: every dataset, its provenance and licence — including the one whose licence is unclear — what is wrong with the Kaggle data, what personal data is held (none), and what the small curated catalogues cannot represent. [docs/runbook.md](docs/runbook.md) is the runbook: starting and stopping, reading the logs, migrations, backup and restore and what it does not cover, the one job that runs on a schedule, a table of symptoms and causes, and what happens when a role is granted (not much, until the next token).

[docs/e5-usability.md](docs/e5-usability.md) is the usability protocol, written before the study rather than after it: what its three comprehension tasks are for, why a task completed after a hint is neither a success nor a failure, how a five-participant sample's intervals are computed, and the threats to validity — the largest being that the facilitator built the system. The participant-facing materials are [the consent form](docs/usability-consent.md) and [the facilitator script](docs/usability-facilitator-script.md).

[docs/e6-conditions.md](docs/e6-conditions.md) covers E6: how much a patient has to say before an
answer is worth giving, the cost of a wrong answer written down as a number so it can be argued
with rather than implied, the threshold that turned out to do nothing, the sweep whose winner was
rejected because the signal it was selected on is confounded — and, at length, why a 0.95 on this
split is a statement about self-consistency and not about patients.

[docs/e4-load.md](docs/e4-load.md) covers E4: what each endpoint costs at ten and at forty requests in flight, what the percentiles do and do not mean on a laptop running SQLite, the two faults the first runs found and what fixing them was worth, and what is still unmeasured — tokens per second, PostgreSQL, more than one process, a long run, and writes.

[docs/surveillance.md](docs/surveillance.md) covers the population-health pillar: what a presentation is counted as, how the syndrome definitions are written and versioned, and what is deliberately absent from a surveillance row. [docs/e3-detection.md](docs/e3-detection.md) covers E3: what each detector finds, how late, how often it cries wolf, and what suppression costs.

The symptom assessment still uses a linear SVC trained from [data/symptom-disease](data/symptom-disease) by `python -m scripts.train_baseline` (`make baseline`). The model is a build artifact: it is never committed, the Docker image trains it at build time, and the tests train their own copy. It is the baseline that the triage research is evaluated against; its limitations are documented in [docs/baseline-model.md](docs/baseline-model.md).

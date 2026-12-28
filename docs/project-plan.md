# CareSentinel: Master's Project Plan

*Working title for the thesis:* **"An AI-Augmented Clinic Platform with Locally-Hosted, Grounded LLM Triage and Privacy-Preserving Population Health Surveillance"**

*Product name:* **CareSentinel**

---

## 1. The idea in one paragraph

A full clinic platform for **patients, doctors and administrators/public-health officers**. Patients complete an **AI symptom interview** that asks adaptive follow-up questions and screens for emergencies. It produces a cited triage recommendation and books the right kind of appointment. Doctors see an **AI pre-visit summary**, run the consultation, and get a draft clinical note and diagnosis codes from an **AI scribe**, which they review and approve. Every closed visit flows, de-identified, into a **population-health engine**. That engine detects unusual spikes in symptoms (possible outbreaks) by region, forecasts demand, and publishes privacy-protected dashboards. All AI runs **locally and for free**: open models via Ollama and open data only, with no patient data leaving the machine.

### Why this is master's-level and not "a bigger CRUD app"

| Criterion | How the project meets it |
|---|---|
| **System design** | Modular service architecture, event-driven data pipeline, FHIR interoperability, role-based security, observability, CI/CD |
| **AI/ML depth** | A hybrid safety pipeline (rules, then a calibrated ML model, then a retrieval-grounded LLM, then guardrails), a model registry, and an evaluation harness |
| **A research contribution** | Measurable research questions with experiments, baselines and published benchmarks (§6) |
| **Privacy/security** | De-identification, k-anonymity / small-number suppression, optional differential privacy, audit trail, OIDC |
| **Real-world relevance** | Clinic operations, clinician-in-the-loop AI and public-health surveillance are all active industry and research topics |

---

## 2. Research questions (the "contribution" chapter of the thesis)

- **RQ1 — Safe local triage.** Can small (≤ 9B parameter), locally-hosted open LLMs inside a hybrid *rules → ML → retrieval-grounded LLM* pipeline match or exceed published symptom-checker triage accuracy, while keeping **under-triage** (sending an emergency to "self-care") near zero?
- **RQ2 — Grounding.** Does retrieval with mandatory citations reduce unsupported medical claims compared with ungrounded generation, and at what latency cost on consumer hardware?
- **RQ3 — Surveillance under privacy.** How early, and with how many false alarms, can syndromic surveillance detect outbreaks injected into the platform's encounter stream? How much detection performance is lost when privacy protections (k-anonymity, differential privacy) are applied?

Each RQ has a baseline, a dataset, metrics and an experiment (§6). RQ1 uses a linear SVC trained on the public symptom-disease dataset, the approach most commonly published for it, as the **baseline to beat**.

---

## 3. The three pillars

Each pillar is split into a **Core** scope (must ship) and a **Stretch** scope (only after Core is excellent).

### Pillar A — Clinic platform

**Core**
- Identity and access: OIDC login (Keycloak), roles (patient, doctor, nurse, receptionist, clinic admin, public-health analyst), MFA for staff, role-based permissions, and an **audit log of every access to patient data**.
- Patients: registration, profile, consent management (re-using the existing `Consent` model), and a health timeline.
- Practitioners and departments: schedules, availability and specialties.
- Scheduling: appointment slots, booking, rescheduling and cancellation, a live **waiting-room queue** (WebSockets), and urgency-aware booking fed by AI triage.
- Encounters (visits): vitals, history, notes, diagnoses (ICD-10), prescriptions, lab orders and results upload.
- Medication safety: allergy and drug–drug interaction checks against an open dataset.
- Notifications: in-app, plus email through a local mail catcher (Mailpit) in development.
- Clinic operations dashboard: appointments, wait times, no-shows, doctor workload.
- **FHIR R4 API** (Patient, Practitioner, Encounter, Condition, Observation, MedicationRequest) plus import of Synthea FHIR bundles to fill the clinic with realistic synthetic patients.

**Stretch**
- Video consultation (self-hosted WebRTC, e.g. LiveKit or Jitsi).
- Multi-clinic tenancy with Postgres row-level security.
- PDF visit summaries and prescriptions.
- A mobile-friendly progressive web app (PWA).

### Pillar B — AI clinical assistant (local LLM)

**Core**
1. **Adaptive symptom interview (patient side).** A chat that asks follow-up questions (onset, duration, severity, age group, pregnancy, red-flag questions). It extracts *structured* symptoms mapped to the symptom vocabulary.
2. **Hybrid triage pipeline.**
   - A deterministic red-flag rule engine runs first, on every turn. It is versioned and its rules are written as reviewable YAML.
   - A retrained, calibrated ML model then produces a top-k list of possible conditions with probabilities.
   - Next, an LLM with retrieval explains the result in plain language with citations, and suggests a triage level: *emergency / urgent / routine / self-care*.
   - Guardrails come last: the output must follow a fixed schema and carry citations; the system never gives dosing; it refuses or escalates when unsure.
3. **Pre-visit summary (doctor side).** A one-screen summary of the interview, red flags, possible conditions and the patient's history, with every claim linked to its source.
4. **Clinician copilot.** Questions over (a) the medical knowledge base and (b) the current patient's record. Every answer cites its source, and the copilot can only see patients the doctor is authorized to see.
5. **AI scribe.** The doctor dictates (local Whisper speech-to-text) or types rough notes. The scribe drafts a SOAP note and suggests ICD-10 codes; the doctor edits and approves. Nothing is saved without approval.
6. **Model gateway.** A single internal interface over Ollama, so models can be swapped and compared. It logs prompts, outputs, latency and the version of each model into the existing `ModelVersion` / `InferenceLog` tables (with patient identifiers removed).

**Stretch**
- Reading lab report PDFs and medical images (a small multimodal model).
- Multilingual interviews.
- A patient-facing explanation of their own visit.

### Pillar C — Population health analytics

**Core**
1. **Event pipeline.** When a visit is closed or a triage completes, an event is published (Redis Streams). A worker de-identifies it, maps symptoms to **syndrome groups** (influenza-like illness, gastrointestinal, fever + rash, respiratory, …), and stores daily counts by region and age band.
2. **Privacy layer.** Small-number suppression (counts below k are hidden), generalization of age and location, and an optional differential-privacy mode for published dashboards (OpenDP).
3. **Outbreak detection.** Standard surveillance algorithms (CDC EARS C1/C2/C3, CUSUM, seasonal baselines) that raise alerts with severity, a map and drill-down.
4. **Forecasting.** Demand and syndrome forecasts (e.g. statsforecast or Prophet) to help with staffing.
5. **Dashboards.** Maps (Leaflet + OpenStreetMap), trends, alerts, and a comparison against public open datasets.
6. **Outbreak simulator.** A tool that injects synthetic outbreaks (known start date, size, region) into the stream. It makes the demo dramatic **and** provides the ground truth for RQ3.

**Stretch**
- Early-warning digests by email.
- Geographic hotspot detection (spatial scan statistics).

---

## 4. The demo story (how the three pillars connect)

1. *Patient* Aisha reports fever, rash and joint pain. The AI interview asks follow-ups and the red-flag check passes. It returns: "possible dengue or chikungunya, urgent — see a doctor within 24h", with citations, and books an urgent slot.
2. *Doctor* opens the queue and sees the pre-visit summary. They dictate notes; the scribe drafts the note and suggests codes; the doctor approves and orders a lab test.
3. The visit closes. A de-identified event reaches the analytics engine.
4. *Public-health analyst*: the outbreak simulator has injected 40 similar cases in one district over 5 days. The **fever + rash** signal crosses the alert threshold, an alert fires, and the map lights up.
5. *Admin* sees forecasted demand rise and adjusts doctor schedules.

The final demo video follows this storyline.

---

## 5. Architecture

```text
                    ┌──────────────── React + TypeScript web app ────────────────┐
                    │ Patient portal │ Clinician workspace │ Admin │ Public health│
                    └───────┬───────────────────────────────────────────┬────────┘
                            │ REST + WebSocket (OIDC tokens)            │
                    ┌───────▼────────┐        ┌──────────────┐          │
   Keycloak (OIDC) ◄┤  Core API      │◄──────►│ AI service   │──► Ollama (local LLMs,
                    │  FastAPI       │  HTTP  │ FastAPI      │    embeddings, Whisper)
                    │  modular       │        │ triage, RAG, │
                    │  monolith      │        │ scribe,      │
                    │  + FHIR API    │        │ guardrails   │
                    └──┬──────────┬──┘        └──────┬───────┘
                       │          │ events           │
                       │    ┌─────▼──────┐           │
                       │    │ Redis      │ queues, streams, cache, pub/sub
                       │    └─────┬──────┘
                       │    ┌─────▼──────────────┐
                       │    │ Analytics worker   │ de-identify, syndromes,
                       │    │                    │ detection, forecasting
                       │    └─────┬──────────────┘
                    ┌──▼──────────▼───────────────────────────────┐
                    │ PostgreSQL + pgvector                        │
                    │ clinical schema │ knowledge + embeddings │   │
                    │ analytics schema (de-identified only)        │
                    └──────────────────────────────────────────────┘
      Observability: OpenTelemetry → Prometheus + Grafana (+ Loki logs)
```

**Design choices to defend in the thesis**
- The **core API stays a modular monolith** (clear module boundaries, one database). The **AI service is separate** because it has different resource needs, scaling and failure behaviour. The **analytics worker is separate** because it is asynchronous and must only see de-identified data: a deliberate security boundary.
- **pgvector instead of a separate vector database**: one fewer system, transactional consistency, and it is good enough at this scale. Measure it, and document the trade-off.
- **Events instead of direct calls** for analytics, so the clinic keeps working if analytics is down.

### Technology stack (all free / open source)

| Layer | Choice |
|---|---|
| Frontend | React, TypeScript, Vite, PrimeReact, TanStack Query, React Hook Form + Zod, ECharts, Leaflet |
| Core API | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic |
| Auth | Keycloak (OIDC, roles, MFA) |
| Database | PostgreSQL + pgvector |
| Messaging / jobs | Redis (Streams, queues, pub/sub) with a worker framework (arq or Celery) |
| Local AI | Ollama with a 7–9B instruction model (candidates: Qwen, Llama, MedGemma, chosen by our own benchmark); a local embedding model; whisper.cpp for speech |
| ML | scikit-learn, calibration, MLflow (local) for experiment tracking |
| Analytics | pandas / polars, statsforecast or Prophet, OpenDP |
| Interop | FHIR R4 (validated with the `fhir.resources` library) |
| Quality | pytest, Vitest, Playwright, k6 (load testing), OWASP ZAP (security scan), Ruff, mypy, ESLint, Prettier |
| DevOps | Docker Compose (one command, with profiles), GitHub Actions CI, optional Kubernetes (kind) deployment manifests |
| Observability | OpenTelemetry, Prometheus, Grafana, Loki |

**Hardware fit (M3, 16 GB):** one 7–9B model at 4-bit quantization (~5–6 GB), plus Postgres, Redis and the apps, fits. Compose **profiles** let you start only what you need (e.g. `--profile ai` and `--profile analytics`).

### Baseline and seed data

| Asset | Role |
|---|---|
| Public symptom-disease dataset ([data/symptom-disease](../data/symptom-disease)) | Seed vocabulary and knowledge catalogue (symptoms, conditions, precautions, diets, workouts, medication references) |
| Linear SVC trained on that dataset with the commonly published recipe (`scripts.train_baseline`) | **The baseline in the RQ1 experiments** (see [baseline-model.md](baseline-model.md)) |

---

## 6. Evaluation plan (the experiments)

| Experiment | Data | Systems compared | Metrics |
|---|---|---|---|
| **E1 Triage & diagnosis (RQ1)** | Published symptom-checker clinical vignettes (Semigran et al., BMJ 2015; follow-up vignette sets) plus our own clinician-style vignettes | (a) baseline SVC (b) retrained calibrated ML (c) LLM alone (d) LLM + retrieval (e) full hybrid pipeline | Top-1 and top-3 diagnosis accuracy, triage accuracy, **under-triage rate**, over-triage rate, calibration (ECE), abstention rate |
| **E2 Grounding (RQ2)** | Question set over the knowledge base | Ungrounded LLM vs. retrieval with citations; 2–3 local models | Citation faithfulness, unsupported-claim rate, answer relevance (RAGAS-style metrics plus a manually labelled sample), latency |
| **E3 Surveillance (RQ3)** | Synthea-generated population plus injected outbreaks of varying size and shape | EARS C1/C2/C3, CUSUM, seasonal baseline; each with and without privacy protection | Detection rate, time to detection, false alarms per month, utility loss under k-anonymity / DP |
| **E4 System** | Load scripts | Whole platform | p95 latency per endpoint, LLM tokens/sec on the M3, throughput, resource use, ZAP findings |
| **E5 Usability** | 5–10 peers acting as patients and doctors | Task scenarios | System Usability Scale (SUS), task success, qualitative feedback |

The ML retraining fixes the known data flaw: only 304 of 4,920 training rows are unique. The new pipeline removes duplicates, splits by **unique symptom profile** so copies cannot leak between training and test, compares several models, calibrates probabilities, and saves metrics and dataset hashes to the model registry.

---

## 7. Open data sources (free)

| Need | Source | Note |
|---|---|---|
| Synthetic patients and visits | **Synthea** (FHIR R4 output) | Open source; gives realistic records and a population for analytics |
| Medical knowledge for retrieval | MedlinePlus health topics (NLM), WHO fact sheets, CDC pages | Check each source's terms of use; store the source URL on every chunk |
| Diagnosis codes | ICD-10-CM (CDC, free) | Avoid SNOMED CT unless the university has a licence |
| Drugs and interactions | RxNorm (NLM) and an open academic interaction dataset | Check terms of use |
| Triage benchmark | Published clinical vignettes (see E1) | Cite them properly |
| Public-health comparison | WHO / Our World in Data open datasets | For dashboard context |

Record the source, licence, version and checksum for each dataset in the existing `DatasetVersion` table, and cite them in the thesis.

---

## 8. Quality bar ("best project" definition of done)

- Every module has unit and API tests; the critical flows have Playwright end-to-end tests; CI is green on every push.
- Readable, formatted code (Prettier, Ruff); typed throughout (mypy strict on new code, TypeScript strict).
- Security: OIDC, role-based permissions on every endpoint, an audit log of patient-data access, secrets only in `.env`, a dependency scan in CI, an OWASP ZAP baseline scan, rate limiting on AI endpoints, and a written threat model.
- AI safety: red-flag rules covered by tests; guardrail tests (prompt injection, dosing requests, out-of-scope questions); the clinician must approve every AI-drafted note; a disclaimer and "seek emergency care" path on every patient screen.
- Accessibility: keyboard navigation, screen-reader labels, colour contrast (axe checks in Playwright).
- Observability: request IDs end-to-end, Grafana dashboards for the API, the AI service and the worker.
- One-command start (`docker compose up`) and seeded demo data with the outbreak scenario.
- Documentation: architecture decision records, API docs, a model card and a data card, plus a runbook.

---

## 9. Build order (phases with exit criteria)

There are no dates. Finish each phase to the quality bar before starting the next. Every phase ends in something demo-able.

| Phase | Build | Done when |
|---|---|---|
| **0. Foundation** | New repository (monorepo); API and web app skeletons; Docker Compose for everything; CI; Keycloak login with roles; audit-log middleware; OpenTelemetry skeleton | `docker compose up` gives a login with 3 roles; CI green |
| **1. Clinic core** | Patients, practitioners, scheduling, queue, visits, prescriptions, labs; Synthea import; FHIR read API; patient and clinician portals | A receptionist books, a doctor completes a visit, the patient sees it on their timeline; FHIR endpoints validate |
| **2. ML rebuild + safety rules** | Deduplicated training pipeline, grouped split, model comparison, calibration, top-k; red-flag engine; model registry; vignette benchmark harness; **baseline E1 results** | Reproducible `train` and `evaluate` commands; metrics stored; red-flag tests pass |
| **3. AI assistant** | Model gateway (Ollama), knowledge ingestion + pgvector, adaptive interview, hybrid triage, pre-visit summary, copilot, scribe, guardrails; **E1 and E2 runs** | The full patient-to-doctor AI flow works offline; experiment results recorded |
| **4. Population health** | Events, de-identification, syndromes, detection algorithms, forecasting, dashboards and maps, outbreak simulator; **E3 runs** | The injected outbreak triggers an alert in the demo; E3 results recorded |
| **5. Hardening & evaluation** | Load and security testing (E4), usability study (E5), accessibility, docs, demo data, optional cloud or Kubernetes deployment | All experiments done; demo video recorded; everything in §8 ticked |
| **6. Thesis** | Write-up, figures, demo video, optionally a short paper or poster from RQ1 or RQ3 | Submitted |

Thesis writing can start during Phase 2: the background, related work and architecture chapters don't depend on results.

### Proposed repository layout

```text
<new-project>/
├── apps/
│   ├── api/                 # Core FastAPI modular monolith
│   │   └── app/modules/{identity,patients,scheduling,encounters,
│   │                    prescriptions,labs,knowledge,triage,fhir,audit}
│   ├── ai-service/          # Model gateway, RAG, interview, scribe, guardrails
│   ├── analytics-worker/    # De-identification, syndromes, detection, forecasting
│   └── web/                 # React app
├── ml/                      # Training pipeline, datasets registry, model cards
├── eval/                    # E1–E5 experiment harnesses, vignettes, results
├── infra/                   # docker-compose, Keycloak realm, Grafana dashboards, k8s
├── docs/                    # Architecture decisions, threat model, thesis figures
└── data/                    # Public datasets used for seeding and the baseline
```

---

## 10. Risks and how to handle them

| Risk | Mitigation |
|---|---|
| Local 7–9B models are weaker than cloud models | The hybrid design: rules and ML carry the safety-critical decisions, while the LLM explains and asks questions. Benchmark several models and report the results honestly; that *is* a finding. |
| Scope is very large | Strict Core vs. Stretch split; vertical slices; don't start Stretch until all Core is at the quality bar |
| Medical safety | Clinician-in-the-loop for every clinical record; no dosing; red-flag rules first; prominent disclaimers; frame it as decision support, not diagnosis |
| Data licensing | Use only sources with clear terms; record the licence per dataset; synthetic patients only, never real patient data |
| Laptop memory (16 GB) | Compose profiles, quantized models, one model loaded at a time, a response cache |
| Synthetic data makes analytics "too clean" | Add noise, reporting delays and weekly/seasonal patterns in the simulator; state this limitation in the thesis |

---

## 11. Decisions (confirmed 24 December 2026)

1. **Name:** CareSentinel. Repository at `~/Documents/CareSentinel`; whether to publish it on GitHub (public or private) is still to be decided.
2. **Identity:** Keycloak (OIDC), see [ADR 0002](adr/0002-keycloak-for-identity.md).
3. **Approvals:** no supervisor or ethics approval is required before building.
4. **Primary research questions:** RQ1 (safe local triage) and RQ3 (surveillance under privacy); RQ2 (grounding) supports them.

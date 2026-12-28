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
| **1: Clinic core** | **In progress.** Patients, staff directory, scheduling, booking and the live queue are done. Visits, prescriptions, labs and FHIR are next. |
| 2: ML rebuild and red-flag rules · 3: AI assistant · 4: Population health · 5: Evaluation | Planned |

What works today:

- **Patients:** staff register and search patients; patients complete their own profile. A record created at reception is linked to the patient's login only when their email is *verified*.
- **Scheduling:** departments, doctors and weekly schedules in the clinic's time zone. Free slots are calculated, and double-booking is impossible, enforced by the database.
- **Appointments:** booking by reception or by patients themselves; check-in, call-in, completion, cancellation and no-show, each allowed only to the right role at the right time.
- **Live queue:** a waiting-room board that updates instantly over WebSockets, urgent patients first, with waiting times.
- **Security:** Keycloak single sign-on with 6 roles, role and ownership checks on every endpoint, and an audit trail recording which user opened which record.
- **Baseline symptom check** and the clinical knowledge catalogue from the original project.

## Quick start (Docker)

Prerequisite: [Docker Desktop](https://www.docker.com/products/docker-desktop/), running.

```bash
cp .env.example .env
docker compose up --build
```

The first start takes a few minutes: it builds the images, imports the Keycloak realm, migrates the database and loads the clinical catalogue.

| Service | URL |
|---|---|
| Web app | <http://localhost:5173> |
| API docs (Swagger) | <http://localhost:8000/docs> |
| Keycloak admin console | <http://localhost:8080> (user `admin`, password from `.env`) |
| Jaeger tracing (optional) | <http://localhost:16686>, via `make up-observability` |

### Demo accounts (development only)

All demo accounts use the password **`CareSentinel-demo-2026`**. The demo clinic (4 departments, 5 practitioners, 12 fictional patients and a queue for today on weekdays) loads automatically.

| Username | Role | What to try |
|---|---|---|
| `reception.demo` | Receptionist | **Patients**: register someone, then book them an appointment. **Today's queue**: check patients in. |
| `doctor.demo` | Doctor (Dr Daniel Okafor) | **Today's queue**: complete the current consultation, then call in the next patient. |
| `patient.demo` | Patient (Aisha Rahman) | **My appointments**: book and cancel. **My profile**. |
| `nurse.demo` | Nurse | Check-in and the patient list |
| `admin.demo` | Clinic admin | **Audit log**: see who opened which patient record |
| `analyst.demo` | Public health analyst | Governance APIs (the population-health dashboards arrive in Phase 4) |

Open the queue as `doctor.demo` in one browser and `reception.demo` in another (or a private window): checking a patient in updates the doctor's screen instantly.

Set `CLINIC_TIMEZONE` in `.env` (for example `Europe/London` or `Asia/Kolkata`) so schedules match your local time. New visitors can also register, and they become patients automatically.

## Repository layout

```text
apps/api/      FastAPI core API: auth, RBAC, audit, clinical catalogue, assessments (Python 3.12)
apps/web/      React + TypeScript + PrimeReact web app
infra/         Keycloak realm, PostgreSQL init scripts
docs/          Project plan, architecture decision records (docs/adr), workflow notes
data/          Public symptom-disease dataset (seed catalogue and baseline training data)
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

Load the clinical catalogue once: `cd apps/api && .venv/bin/python -m scripts.seed_database && .venv/bin/python -m scripts.import_symptom_catalog`.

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
- **Authorization:** role checks in the API are the security boundary; the UI only hides what a user cannot use.
- **Audit:** each authenticated request records the user, route template, outcome, IP, user agent and request ID. Query strings are never recorded, because search text can contain health information.

See [docs/adr](docs/adr) for the reasoning behind these choices.

## Baseline model

The symptom assessment uses a linear SVC trained from [data/symptom-disease](data/symptom-disease) by `python -m scripts.train_baseline` (`make baseline`). The model is a build artifact: it is never committed, the Docker image trains it at build time, and the tests train their own copy. It is the baseline that the triage research is evaluated against; its limitations are documented in [docs/baseline-model.md](docs/baseline-model.md).

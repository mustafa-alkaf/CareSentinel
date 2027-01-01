# CareSentinel API

FastAPI modular monolith: identity and roles, audit trail, clinical knowledge catalogue, and symptom assessments. Python 3.12, SQLAlchemy 2, Alembic, PostgreSQL.

## Run

The easiest way is the full Docker stack from the repository root (`docker compose up --build`). To run the API directly with hot reload:

```bash
cp .env.example .env
docker compose up -d db keycloak     # from the repository root
python3.12 -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[dev]"
alembic upgrade head
python -m scripts.seed_database      # roles
python -m scripts.train_baseline          # baseline model from data/symptom-disease
python -m scripts.train_symptom_model      # retrained, calibrated model (optional; see docs/symptom-model.md)
python -m scripts.import_symptom_catalog  # clinical catalogue from data/symptom-disease
python -m scripts.import_icd10            # ICD-10-CM codes from data/icd10cm (needed for diagnoses)
python -m scripts.seed_demo_clinic   # optional: fictional demo clinic
python -m scripts.detect                  # run the outbreak detectors over yesterday's counts
python -m scripts.seed_surveillance       # optional: a generated surveillance history for the screens
python -m scripts.api_surface             # regenerate docs/api-surface.md (--check in CI)
uvicorn app.main:app --reload --port 8000
```

Open <http://127.0.0.1:8000/docs>. To call protected endpoints from Swagger, sign in to the web app, then paste an access token into **Authorize**.

## Layout

```text
app/api/routes/   HTTP endpoints (thin: validate, call a service, return a schema)
app/api/deps.py   Authentication and role dependencies (require_roles)
app/core/         Settings, security (token validation), logging, middleware, telemetry,
                  response headers and rate limits
app/services/     Business logic: assessments, catalogue, identity provisioning, audit,
                  and surveillance (de-identified counts against the syndrome definitions)
app/models/       SQLAlchemy models    app/schemas/   Pydantic request/response models
app/ml/           Framework-independent inference for the baseline SVC model
app/llm/          The model gateway: one way in for every language-model call
app/knowledge/    The reference corpus, embedded, and hybrid search over it
alembic/          Migrations (the only way the schema changes)
app/api/surface.py  The API's own permission table, read off its route guards (ADR 0022)
scripts/          Seed, import, audit, training and experiment commands
```

## Endpoints

Every route and the guard it carries is generated from the application into
[docs/api-surface.md](../../docs/api-surface.md) (`make api-surface`), which is the authority on
what is open. The table below adds what a generated one cannot see: the rules a handler decides
for itself, such as needing a care relationship or being the doctor on that visit.

| Endpoint | Access |
|---|---|
| `GET /api/v1/health`, `/platform`, `/symptoms`, `/conditions[/{id}]` | Public |
| `POST /api/v1/assessments/predict`, `GET /assessments/{id}[/result]` | Public (anonymous symptom check) |
| `GET /api/v1/me` | Any signed-in user |
| `GET /api/v1/departments`, `/practitioners`, `/practitioners/{id}/schedule`, `/practitioners/{id}/slots?date=` | Any role (patients book from the directory; an account with no role yet is refused) |
| `POST /api/v1/departments`, `POST /practitioners`, `PUT /practitioners/{id}/schedule` | Clinic admin |
| `GET /api/v1/practitioners/me` | Staff linked to a practitioner record |
| `GET, POST /api/v1/patients`, `GET, PATCH /patients/{id}`, `GET /patients/{id}/appointments` | Staff |
| `GET, POST, PUT /api/v1/patients/me` | Patient (own profile) |
| `POST /api/v1/appointments` | Front desk (for any patient) or patient (for themselves) |
| `GET /api/v1/appointments/mine` | Patient (their own) |
| `GET /api/v1/appointments/{id}`, `POST /appointments/{id}/cancel` | Staff, or the patient who owns it |
| `POST /api/v1/appointments/{id}/check-in`, `/no-show` | Receptionist, nurse, clinic admin |
| `POST /api/v1/appointments/{id}/start`, `/complete` | The assigned doctor only |
| `GET /api/v1/queue?date=&practitioner_id=` | Staff |
| `WS /api/v1/queue/events` | Staff (token sent as the first message) |
| `GET /api/v1/model-versions`, `/dataset-versions` | Clinic admin, public health analyst |
| `GET /api/v1/assistant/status` | Patient, doctor, nurse, clinic admin (per-task figures: clinic admin) |
| `GET /api/v1/assistant/knowledge/search`, `POST /assistant/knowledge/ask` | Doctor, nurse |
| `POST /api/v1/assistant/interview` | Patient (about themselves), doctor, nurse (`audience: clinician` is staff only) |
| `GET /api/v1/assistant/interview/vocabulary` | Patient, doctor, nurse |
| `GET /api/v1/patients/{id}/pre-visit` | Doctor, nurse, with a care relationship |
| `POST /api/v1/patients/{id}/copilot` | Doctor, nurse, with a care relationship |
| `POST /api/v1/encounters/{id}/scribe` | The doctor on that visit, while it is open |
| `POST /api/v1/assistant/interview/decide` | Patient (about themselves), doctor, nurse |
| `GET /api/v1/surveillance/definitions`, `/surveillance/counts`, `/surveillance/signals`, `/surveillance/forecast` | Public health analyst, clinic admin |
| `GET /api/v1/audit-events` | Clinic admin |

Any request that carries a bearer token is authenticated and audited, even on public endpoints; an invalid token is rejected with 401. If Keycloak's signing keys are unreachable the API returns 503.

## Configuration

All settings are environment variables (see `.env.example` and `app/core/config.py`). The important ones:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection (SQLite is accepted for tests and the browser tests; it is given write-ahead logging and a busy timeout, because one writer at a time is not enough for a threaded API) |
| `OIDC_ISSUER`, `OIDC_AUDIENCE` | Expected token issuer and audience |
| `OIDC_JWKS_URL` | Internal URL for signing keys, when the issuer host is not reachable from the API (Docker) |
| `CORS_ORIGINS` | Comma-separated browser origins |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Enables OpenTelemetry tracing when set |
| `CLINIC_TIMEZONE` | IANA time zone of the clinic's schedules (timestamps are stored in UTC) |
| `SYMPTOM_DATA_DIR`, `BASELINE_MODEL_PATH` | Location of the trusted baseline model and CSV data |
| `LLM_BACKEND`, `OLLAMA_URL`, `LLM_MODEL` | The local language model; `auto` falls back to deterministic answers when none is installed ([docs/ai-assistant.md](../../docs/ai-assistant.md)) |
| `HTTPS_ONLY` | Send `Strict-Transport-Security`. Set it where something terminates TLS in front of the API; leaving it off on a laptop is deliberate ([app/core/headers.py](app/core/headers.py)) |
| `API_DOCS_ENABLED` | Serve `/docs` and `/redoc`, which load Swagger UI from a CDN. `/openapi.json` is unaffected |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_WINDOW_SECONDS`, `RATE_LIMIT_ASSISTANT_REQUESTS`, `RATE_LIMIT_PUBLIC_REQUESTS` | Rate limits on the endpoints that occupy the local model and on the public symptom checker, counted per process ([app/core/limits.py](app/core/limits.py)) |
| `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, `DATABASE_POOL_TIMEOUT_SECONDS` | How many requests are served at once, and the room above that for the audit write each one makes while its own session is still open. The overflow must be at least the pool size or the API refuses to start ([docs/e4-load.md](../../docs/e4-load.md)) |
| `SYNDROME_DEFINITIONS_PATH`, `SURVEILLANCE_DIGEST_KEY` | The reviewed syndrome definitions, and the key behind the digest that counts a visit once ([docs/surveillance.md](../../docs/surveillance.md)) |

## Checks

```bash
ruff check . && ruff format --check . && mypy app scripts
pytest -m "not postgres"     # fast suite on in-memory SQLite
TEST_DATABASE_URL=postgresql+psycopg://caresentinel:caresentinel-dev@localhost:5432/caresentinel_test pytest -m postgres
```

Authentication tests sign real RS256 tokens with a throwaway key, so the complete validation path is exercised without Keycloak.

The load test runs against a real server rather than the test client:

```bash
../../scripts/run-load.sh                              # 10 requests in flight for 30 seconds
../../scripts/run-load.sh --concurrency 40 --seconds 30
```

It builds a temporary SQLite clinic, starts uvicorn, calls fifteen endpoints in rotation and writes
percentiles to `docs/experiments/e4-load.json`. What the numbers mean, and the two problems the first
runs found, are in [docs/e4-load.md](../../docs/e4-load.md).

## Migrations

```bash
alembic upgrade head
alembic revision --autogenerate -m "describe the change"   # always review the generated file
alembic downgrade -1
```

The baseline model (`artifacts/baseline-svc.pkl`) is a pickle and is loaded as trusted code: always build it with `scripts.train_baseline`, never use a model file from anywhere else.

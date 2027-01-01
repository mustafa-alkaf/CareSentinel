#!/usr/bin/env bash
# Run CareSentinel on this machine and open it in a browser — no Docker, no Keycloak, no Postgres.
#
# Builds (once) a SQLite clinic full of invented people under .demo/, starts the API and the web
# app, and writes a local page that signs you in as any demo role. Everything it starts is stopped
# on exit; the database is kept, so the next run is quick and your changes are still there.
#
#   ./scripts/run-demo.sh              # reuse the existing demo clinic, or build one
#   ./scripts/run-demo.sh --fresh      # throw it away and build a new one
#
# Prerequisites: `make setup` (the API virtualenv and the web dependencies).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API="$ROOT/apps/api"
WEB="$ROOT/apps/web"
WORK="$ROOT/.demo"
PIDS=()
FRESH=0

for argument in "$@"; do
  case "$argument" in
    --fresh) FRESH=1 ;;
    -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $argument" >&2; exit 2 ;;
  esac
done

cleanup() {
  echo ""
  echo "▸ Stopping"
  for pid in "${PIDS[@]:-}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${PIDS[@]:-}"; do wait "$pid" 2>/dev/null || true; done
  # The sign-in page holds real (if worthless) tokens: it does not outlive the server.
  rm -f "$WEB/public/demo.html"
}
trap cleanup EXIT INT TERM

for port in 8000 8099 5173; do
  if lsof -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "Port $port is already in use; stop whatever is running there first." >&2
    exit 1
  fi
done

[ "$FRESH" = 1 ] && rm -rf "$WORK"
mkdir -p "$WORK"

export DATABASE_URL="sqlite:///$WORK/demo.db"
export OIDC_ISSUER="http://e2e.caresentinel.invalid/realms/caresentinel"
export OIDC_JWKS_URL="http://127.0.0.1:8099/jwks.json"
export BASELINE_MODEL_PATH="$WORK/baseline-svc.pkl"
export SYMPTOM_MODEL_PATH="$WORK/symptom-model.pkl"
# With no local model installed the assistant answers from reviewed wording and says so.
export LLM_BACKEND="${LLM_BACKEND:-auto}"
export APP_ENV=development

echo "▸ Signing keys for the demo sessions"
node "$WEB/tests/e2e/support/generate-keys.mjs" >/dev/null
"$API/.venv/bin/python" -m http.server 8099 --bind 127.0.0.1 --directory "$WEB/tests/e2e/.auth" >/dev/null 2>&1 &
PIDS+=($!)

if [ ! -f "$WORK/demo.db" ]; then
  echo "▸ Building the demo clinic (a few minutes, once)"
  (
    cd "$API"
    echo "  · creating the schema"
    .venv/bin/alembic upgrade head >/dev/null
    echo "  · training the symptom models"
    .venv/bin/python -m scripts.train_baseline >/dev/null
    # --register records the dataset and model versions, so System status names the model that is
    # actually answering rather than reporting it as unregistered.
    .venv/bin/python -m scripts.train_symptom_model --repeats 1 --register >/dev/null
    .venv/bin/python -m scripts.seed_database >/dev/null
    echo "  · importing the symptom catalogue and ICD-10"
    .venv/bin/python -m scripts.import_symptom_catalog >/dev/null
    .venv/bin/python -m scripts.import_icd10 >/dev/null
    echo "  · seeding patients, staff, schedules and today's queue"
    .venv/bin/python -m scripts.seed_demo_clinic
    echo "  · seeding a year of surveillance history"
    .venv/bin/python -m scripts.seed_surveillance --days 365 >/dev/null
  )
else
  echo "▸ Reusing the demo clinic in .demo (--fresh to rebuild it)"
fi

echo "▸ Starting the API on http://127.0.0.1:8000"
(cd "$API" && exec .venv/bin/uvicorn app.main:app --port 8000 >"$WORK/api.log" 2>&1) &
PIDS+=($!)
for _ in $(seq 1 40); do curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null && break; sleep 1; done
if ! curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null; then
  echo "The API did not come up. Its log:" >&2
  tail -n 40 "$WORK/api.log" >&2
  exit 1
fi

echo "▸ Writing the demo sign-in page"
node "$ROOT/scripts/demo-session.mjs"

echo "▸ Starting the web app"
(cd "$WEB" && exec npm run dev -- --host 127.0.0.1 --port 5173 >"$WORK/web.log" 2>&1) &
PIDS+=($!)
for _ in $(seq 1 40); do curl -sf http://127.0.0.1:5173/ >/dev/null && break; sleep 1; done

cat <<BANNER

  CareSentinel is running.

    Open        http://127.0.0.1:5173/demo.html     ← pick a role, and you are signed in as them
    The app     http://127.0.0.1:5173/
    The API     http://127.0.0.1:8000/api/v1/docs   ← every endpoint, with its permissions

  Use 127.0.0.1 rather than localhost: a session is per origin, and the two are different origins.
  Logs: $WORK/api.log and $WORK/web.log.  Press Ctrl-C to stop.

BANNER

wait

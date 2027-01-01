#!/usr/bin/env bash
# Run the Playwright browser tests against a real API, without Docker or Keycloak.
#
# Uses a temporary SQLite database with the demo clinic, throwaway token-signing keys
# (the API trusts their public half), and stops everything it started on exit.
# Prerequisites: `make setup` (API virtualenv and web dependencies).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API="$ROOT/apps/api"
WEB="$ROOT/apps/web"
WORK="$(mktemp -d)"
PIDS=()

cleanup() {
  for pid in "${PIDS[@]:-}"; do kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; done
  rm -rf "$WORK"
}
trap cleanup EXIT

for port in 8000 8099 5173; do
  if lsof -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "Port $port is already in use; stop whatever is running there first." >&2
    exit 1
  fi
done

echo "▸ Generating throwaway signing keys"
node "$WEB/tests/e2e/support/generate-keys.mjs"
"$API/.venv/bin/python" -m http.server 8099 --bind 127.0.0.1 --directory "$WEB/tests/e2e/.auth" >/dev/null 2>&1 &
PIDS+=($!)

echo "▸ Preparing a temporary database with the demo clinic"
export DATABASE_URL="sqlite:///$WORK/e2e.db"
export OIDC_ISSUER="http://e2e.caresentinel.invalid/realms/caresentinel"
export OIDC_JWKS_URL="http://127.0.0.1:8099/jwks.json"
export BASELINE_MODEL_PATH="$WORK/baseline-svc.pkl"
export SYMPTOM_MODEL_PATH="$WORK/symptom-model.pkl"
# The assistant's triage decision needs a trained classifier, and a fresh clone has none.
export LLM_BACKEND="${LLM_BACKEND:-stub}"
(
  cd "$API"
  .venv/bin/python -m scripts.train_baseline >/dev/null
  .venv/bin/python -m scripts.train_symptom_model --repeats 1 >/dev/null
  .venv/bin/alembic upgrade head >/dev/null
  .venv/bin/python -m scripts.seed_database >/dev/null
  .venv/bin/python -m scripts.import_symptom_catalog >/dev/null
  .venv/bin/python -m scripts.import_icd10 >/dev/null
  .venv/bin/python -m scripts.seed_demo_clinic
  .venv/bin/python -m scripts.seed_surveillance --days 120 >/dev/null
)

echo "▸ Starting the API"
(cd "$API" && exec .venv/bin/uvicorn app.main:app --port 8000 >"$WORK/api.log" 2>&1) &
PIDS+=($!)
for _ in $(seq 1 30); do curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null && break; sleep 1; done

echo "▸ Running Playwright (it starts the web app itself)"
cd "$WEB"
if ! npx playwright test "$@"; then
  echo "API log:" && tail -n 50 "$WORK/api.log"
  exit 1
fi

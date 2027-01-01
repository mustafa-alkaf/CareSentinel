#!/usr/bin/env bash
# Run E4: start an API with the demo clinic and measure what its endpoints cost to call.
#
# Mirrors scripts/run-e2e.sh — a temporary SQLite database, throwaway token-signing keys, and
# everything it starts stopped on exit — because the load figures should be measured against the
# same thing the browser tests run against, and not against a second arrangement that might
# differ in some way nobody wrote down.
#
# Arguments are passed to scripts.load_test (for example --concurrency 25 --seconds 60).
# Prerequisites: `make setup`.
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

for port in 8000 8099; do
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
export DATABASE_URL="sqlite:///$WORK/load.db"
export OIDC_ISSUER="http://e2e.caresentinel.invalid/realms/caresentinel"
export OIDC_JWKS_URL="http://127.0.0.1:8099/jwks.json"
export BASELINE_MODEL_PATH="$WORK/baseline-svc.pkl"
export SYMPTOM_MODEL_PATH="$WORK/symptom-model.pkl"
export LLM_BACKEND="${LLM_BACKEND:-stub}"
# Nothing here is a rate-limit experiment: the limits are tested in tests/test_hardening.py, and
# leaving them on would measure how fast requests can be refused.
export RATE_LIMIT_ENABLED="${RATE_LIMIT_ENABLED:-false}"
# Access logging is on in production and therefore on here; a measurement with it off would be
# of a server nobody runs.
(
  cd "$API"
  .venv/bin/python -m scripts.train_baseline >/dev/null
  .venv/bin/python -m scripts.train_symptom_model --repeats 1 >/dev/null
  .venv/bin/alembic upgrade head >/dev/null
  .venv/bin/python -m scripts.seed_database >/dev/null
  .venv/bin/python -m scripts.import_symptom_catalog >/dev/null
  .venv/bin/python -m scripts.import_icd10 >/dev/null
  .venv/bin/python -m scripts.seed_demo_clinic
  .venv/bin/python -m scripts.seed_surveillance --days 180 >/dev/null
)

echo "▸ Starting the API"
(cd "$API" && exec .venv/bin/uvicorn app.main:app --port 8000 --log-level warning >"$WORK/api.log" 2>&1) &
API_PID=$!
PIDS+=("$API_PID")
for _ in $(seq 1 40); do curl -sf http://127.0.0.1:8000/api/v1/health >/dev/null && break; sleep 1; done

before=$(ps -o rss= -p "$API_PID" | tr -d ' ')
echo "▸ Measuring (API resident memory before: $((before / 1024)) MiB)"
cd "$API"
set +e
.venv/bin/python -m scripts.load_test "$@"
STATUS=$?
set -e
after=$(ps -o rss= -p "$API_PID" | tr -d ' ')
cpu=$(ps -o time= -p "$API_PID" | tr -d ' ')
echo "▸ API resident memory after: $((after / 1024)) MiB; CPU time used: $cpu"

if [ "$STATUS" -ne 0 ]; then
  echo "Some endpoints did not answer as expected. API log:" >&2
  tail -n 40 "$WORK/api.log" >&2
fi
exit "$STATUS"

#!/bin/sh
# Optionally prepare the database before starting the API. Every step is idempotent.
set -eu

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  echo "Applying database migrations"
  alembic upgrade head
  echo "Seeding roles and importing the symptom catalogue"
  python -m scripts.seed_database
  python -m scripts.import_symptom_catalog
fi

if [ "${SEED_DEMO_DATA:-0}" = "1" ]; then
  echo "Seeding the demonstration clinic (fictional people only)"
  python -m scripts.seed_demo_clinic
fi

exec "$@"

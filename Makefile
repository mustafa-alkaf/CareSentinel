# Common developer commands. Run `make help` for the list.
.DEFAULT_GOAL := help
API := apps/api
WEB := apps/web

.PHONY: help setup up up-observability down logs api web test lint format e2e baseline audit-data knowledge knowledge-check ground detect detect-evaluate train evaluate api-surface load usability conditions

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

setup: ## Create local environments for the API and the web app
	test -f .env || cp .env.example .env
	test -f $(API)/.env || cp $(API)/.env.example $(API)/.env
	test -f $(WEB)/.env || cp $(WEB)/.env.example $(WEB)/.env
	cd $(API) && python3.12 -m venv .venv && .venv/bin/python -m pip install -e ".[dev]" && .venv/bin/python -m scripts.train_baseline
	cd $(WEB) && npm ci

up: ## Start the whole stack in Docker (web :5173, API :8000, Keycloak :8080)
	test -f .env || cp .env.example .env
	docker compose up --build -d
	@echo "Web: http://localhost:5173  API docs: http://localhost:8000/docs  Keycloak: http://localhost:8080"

up-observability: ## Start the stack with Jaeger tracing (http://localhost:16686)
	OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 docker compose --profile observability up --build -d

down: ## Stop the stack (data is kept)
	docker compose --profile observability down

logs: ## Follow logs from all containers
	docker compose logs -f

api: ## Run the API locally with auto-reload (needs the db and keycloak containers)
	docker compose up -d db keycloak
	cd $(API) && .venv/bin/alembic upgrade head && .venv/bin/uvicorn app.main:app --reload --port 8000

web: ## Run the web app locally with hot reload
	cd $(WEB) && npm run dev

test: ## Run all fast tests
	cd $(API) && .venv/bin/python -m pytest -m "not postgres"
	cd $(WEB) && npm test

lint: ## Lint, format-check and type-check everything
	cd $(API) && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy app scripts
	cd $(WEB) && npm run format:check && npm run lint && npm run typecheck

format: ## Auto-format all code
	cd $(API) && .venv/bin/ruff format . && .venv/bin/ruff check --fix .
	cd $(WEB) && npm run format

e2e: ## Browser tests against a real API (temporary SQLite database, no Docker needed)
	./scripts/run-e2e.sh

load: ## Run E4 (the load test) against a real API and record docs/experiments/e4-load.json
	./scripts/run-load.sh

usability: ## Score E5 from data/usability/responses (refuses to report a study with no participants)
	cd $(API) && .venv/bin/python -m scripts.score_usability --report ../../docs/experiments/e5-usability.json

conditions: ## Fetch the external datasets and rebuild data/conditions (the condition knowledge base)
	cd $(API) && .venv/bin/python -m scripts.fetch_conditions && .venv/bin/python -m scripts.build_condition_kb

conditions-evaluate: ## E6 — measure the condition ranking on DDXPlus's held-out test split
	cd $(API) && .venv/bin/python -m scripts.evaluate_condition_kb --split test \
		--out ../../docs/experiments/e6-conditions.json

conditions-sweep: ## E6 — sweep the ranking thresholds on the validation split (never on test)
	cd $(API) && .venv/bin/python -m scripts.evaluate_condition_kb --split validate --limit 8000 --sweep \
		--out ../../docs/experiments/e6-conditions-sweep.json

baseline: ## Retrain the baseline symptom classifier and check its reference predictions
	cd $(API) && .venv/bin/python -m scripts.train_baseline && .venv/bin/python -m scripts.check_baseline_predictions

train: ## Retrain the symptom model, compare candidates, and record the result in docs/experiments
	cd $(API) && .venv/bin/python -m scripts.train_symptom_model --report ../../docs/experiments/symptom-model.json

evaluate: ## Run E1 (triage over the clinical vignettes) and record the result in docs/experiments
	cd $(API) && .venv/bin/python -m scripts.evaluate_triage --report ../../docs/experiments/e1-triage.json

knowledge: ## Embed the reference corpus so the assistant can search it (needs the database)
	cd $(API) && .venv/bin/python -m scripts.build_knowledge_index

knowledge-check: ## Report whether the stored knowledge index matches the current reference data
	cd $(API) && .venv/bin/python -m scripts.build_knowledge_index --check

ground: ## Run E2 (retrieval and grounding over the question set) and record the result
	cd $(API) && .venv/bin/python -m scripts.evaluate_grounding --report ../../docs/experiments/e2-grounding.json

api-surface: ## Regenerate docs/api-surface.md, the permission table read off the API itself
	cd $(API) && .venv/bin/python -m scripts.api_surface

detect: ## Run the outbreak detectors over yesterday's counts and record any alarms
	cd $(API) && .venv/bin/python -m scripts.detect

detect-evaluate: ## Run E3 (detection over simulated outbreaks, with and without suppression)
	cd $(API) && .venv/bin/python -m scripts.evaluate_detection --report ../../docs/experiments/e3-detection.json

audit-data: ## Check the public dataset's advice columns for misfiled rows
	cd $(API) && .venv/bin/python -m scripts.audit_dataset_advice --report ../../docs/experiments/dataset-advice-audit.json

# 0001: Monorepo with a modular-monolith core API

**Status:** Accepted (Phase 0)

## Context
CareSentinel has a web app, a core API, and will gain an AI service and an analytics worker. One developer builds it, and changes often span several parts at once (for example, a new API field and the page that shows it).

## Decision
- One repository with `apps/` (api, web, later ai-service and analytics-worker), `infra/`, `docs/` and `data/`.
- The core API is a **modular monolith**: one deployable unit and one database, with modules (identity, patients, scheduling, …) that talk through service functions, not each other's tables.
- Separate services only where there is a concrete reason: the AI service has different resource needs and failure modes; the analytics worker is asynchronous and must see only de-identified data.

## Consequences
- Atomic commits and one CI pipeline across the stack; simple local development.
- Module boundaries are enforced by convention and review, not by the network. They must be kept clean so a module can be extracted later if needed.

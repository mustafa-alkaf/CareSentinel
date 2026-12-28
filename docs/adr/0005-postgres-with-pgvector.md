# 0005: PostgreSQL with pgvector as the single database

**Status:** Accepted (Phase 0)

## Context
The platform needs relational clinical data, a time-series of de-identified counts, and vector search for retrieval-augmented generation.

## Decision
- One PostgreSQL instance (`pgvector/pgvector` image) with separate schemas for clinical data, knowledge and embeddings, and de-identified analytics.
- No separate vector database: pgvector is sufficient at this scale and keeps data transactionally consistent.
- Alembic owns the schema; CI applies every migration to real PostgreSQL, checks it matches the models, and tests the downgrade.

## Consequences
- Fewer systems to run, back up and secure.
- Vector search performance will be measured in Phase 3 and revisited if it becomes a bottleneck.

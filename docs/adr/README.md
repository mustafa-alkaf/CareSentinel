# Architecture decision records

Short records of significant decisions: the context, the decision, and its consequences. A record is never edited after acceptance; a new record supersedes it.

| # | Decision | Status |
|---|---|---|
| [0001](0001-monorepo-and-modular-monolith.md) | Monorepo with a modular-monolith core API | Accepted |
| [0002](0002-keycloak-for-identity.md) | Keycloak (OIDC) for identity and roles | Accepted |
| [0003](0003-audit-every-authenticated-request.md) | Audit every authenticated request in middleware | Accepted |
| [0004](0004-local-open-models-only.md) | Local open models only for AI features | Accepted |
| [0005](0005-postgres-with-pgvector.md) | PostgreSQL with pgvector as the single database | Accepted |
| [0006](0006-live-queue-signals-without-patient-data.md) | Live queue: WebSocket signals that carry no patient data | Accepted |
| [0007](0007-browser-tests-sign-their-own-tokens.md) | Browser tests sign their own tokens with throwaway keys | Accepted |

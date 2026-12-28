# 0007: Browser tests sign their own tokens with throwaway keys

**Status:** Accepted (Phase 1)

## Context
Most screens need a signed-in user with a specific role. Running Keycloak in every test run is slow and fragile, and scripting its login page tests Keycloak rather than CareSentinel. Mocking authentication inside the API, however, would leave the real token validation untested.

## Decision
- Each run generates a fresh RSA key pair (`apps/web/tests/e2e/support/generate-keys.mjs`). The keys are git-ignored and never reused.
- The API runs unchanged, configured with `OIDC_JWKS_URL` pointing at the test public key and a test-only `OIDC_ISSUER`. It validates signature, issuer, audience and expiry exactly as in production.
- Playwright signs real tokens for each demo role and places them where the OIDC client library stores a completed login, so the app starts signed in.
- `scripts/run-e2e.sh` (and `make e2e`) runs the whole suite locally on a temporary SQLite database; CI runs it on PostgreSQL.

## Consequences
- The full authenticated stack (API authorization, audit, UI role rules, WebSockets) is exercised on every push, in seconds.
- The Keycloak login page and token refresh are not covered by these tests. They are checked manually against the Docker stack, and a Keycloak-backed smoke test can be added later.

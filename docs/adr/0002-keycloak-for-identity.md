# 0002: Keycloak (OIDC) for identity and roles

**Status:** Accepted (Phase 0)

## Context
The platform has six roles, self-registering patients, and staff who should use multi-factor authentication. Writing password storage, reset flows, MFA and session management by hand is error-prone and hard to defend in a security review.

## Decision
- Keycloak is the identity provider. The web app uses the authorization-code flow with PKCE (`oidc-client-ts`); tokens live in session storage.
- The API validates RS256 access tokens locally against the realm's cached signing keys, and checks issuer, audience (`caresentinel-api`) and expiry. If the keys cannot be fetched the API returns 503 rather than accepting tokens.
- Keycloak realm roles are the single source of roles. The API provisions a local `users` row on first login (linked by `external_subject`) so records and audit events have a stable foreign key, and it re-synchronizes roles from every token.
- The realm is version-controlled (`infra/keycloak/caresentinel-realm.json`) and imported on start.

## Consequences
- Standards-based SSO, MFA, brute-force protection and self-registration without custom code.
- One more container (and its own database) in the stack.
- Inside Docker, the browser and the API reach Keycloak by different hostnames. A fixed `KC_HOSTNAME` keeps the token issuer stable, and `OIDC_JWKS_URL` points the API at the internal address.
- Role changes take effect when a token is refreshed (at most 5 minutes).

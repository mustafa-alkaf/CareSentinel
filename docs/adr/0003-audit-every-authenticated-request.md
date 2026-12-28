# 0003: Audit every authenticated request in middleware

**Status:** Accepted (Phase 0)

## Context
Health platforms must be able to answer "who accessed what, and when". Auditing only selected endpoints risks gaps as features are added.

## Decision
- A request middleware records an `audit_events` row for **every** request that carries a valid token, including denied (403) ones: actor, route *template* (not concrete IDs), status, duration, IP, user agent and request ID.
- Query strings and bodies are never recorded, because they can contain health information.
- Audit records are written in their own transaction, so a request that rolls back is still audited.
- If writing the audit record fails, the request still succeeds and the failure is logged at error level ("fail open"). This is acceptable for a research prototype; a production deployment should alert on it or fail closed.
- Phase 1 adds domain events (for example "viewed patient record X") on top of this access log.

## Consequences
- Complete coverage by default; new endpoints need no extra code.
- One extra insert per authenticated request; acceptable at this scale, and it can move to an asynchronous queue later.

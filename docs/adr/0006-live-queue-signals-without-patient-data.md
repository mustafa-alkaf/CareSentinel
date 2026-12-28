# 0006: Live queue: WebSocket signals that carry no patient data

**Status:** Accepted (Phase 1)

## Context
Reception and doctors work from the same waiting-room board, so a check-in at the desk must appear on the doctor's screen at once. Pushing patient details over a second channel would bypass the REST API's role checks and audit trail.

## Decision
- The API pushes only `{"type": "queue.changed", "date": "…"}` over a WebSocket (`/api/v1/queue/events`). Clients then re-fetch the queue through the normal, authorized and audited `GET /api/v1/queue`.
- The access token is sent as the **first message**, not in the URL, because URLs end up in server and proxy logs. Unauthenticated clients are closed with code 4401 and non-staff with 4403. Each connection is audited.
- Fan-out is in-process (one API process). The web client also re-fetches every 30 seconds and reconnects with exponential backoff.

## Consequences
- One code path (REST) enforces permissions and auditing for all patient data.
- One extra request per change per client, which is negligible at clinic scale.
- Several API replicas would each have only their own subscribers. Phase 4 introduces Redis pub/sub for the event pipeline, and the notifier moves onto it.

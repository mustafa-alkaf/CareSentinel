# Threat model

What this system protects, from whom, by what means — and, at the end and in detail, what it
does not protect and why not. The second list is the more useful one. A threat model whose
conclusion is that everything is handled is a marketing document.

## Scope, honestly stated

CareSentinel is a master's research prototype. It is seeded with a fabricated clinic, it runs on
one machine, and **it has never held a real patient record**. Several decisions below would be
wrong for a system that did, and are marked where they appear. The model is written as though
the system were deployed, because that is the only way to find out what deploying it would
require — and the gap between this document and a deployable system is itself a result.

The system boundary: a browser, one FastAPI process, one PostgreSQL database, Keycloak, and a
local Ollama instance. Nothing clinical leaves the machine ([ADR 0004](adr/0004-local-open-models-only.md)).

## What is worth protecting

Ranked by what it would cost to lose, not by how interesting it is to attack.

1. **The clinical record.** Identified patients with diagnoses, medicines, allergies, vitals and
   notes. Disclosure is irreversible: a leaked diagnosis cannot be withdrawn.
2. **The link between a person and a surveillance count.** The counts themselves are not
   sensitive; the link would be, which is why it does not exist
   ([ADR 0019](adr/0019-a-surveillance-event-carries-no-way-back-to-the-patient.md)).
3. **The integrity of the reference data.** The red-flag rules, the syndrome definitions, the
   formulary and the lab catalogue. A changed rule does not leak anything; it under-triages a
   patient. This is the asset whose *integrity* matters more than its confidentiality, and the
   one most likely to be overlooked for that reason.
4. **The audit log.** It is the only record of who opened what. An attacker who can edit it can
   make their own access unremarkable.
5. **Availability of the queue and the record during a clinic session.** A clinic that cannot see
   its waiting room falls back to paper; a clinic that cannot see allergies prescribes blind.
6. **Tokens and the Keycloak realm.** The keys to everything above.
7. **The model call log.** Prompts and answers, with identifiers removed by shape and by name
   (`app/llm/redaction.py`). Sensitive, but less so than the record it was drawn from.

## Who the adversaries are

| | Who | What they can do | Why they bother |
|---|---|---|---|
| **A1** | A curious member of staff with a valid login | Everything their role allows, from inside | Somebody they know is a patient |
| **A2** | A patient | Their own account, and anything they can guess about other identifiers | Curiosity, or another patient they know |
| **A3** | An unauthenticated caller on the network | The public endpoints, and anything unguarded | Opportunism; automated scanning |
| **A4** | Someone who has stolen a session or a token | Whatever that account allows, until it expires | Targeted access |
| **A5** | Someone who can edit the reference data or the code | Change a rule, a definition, a migration | Sabotage, or an accident with the same effect |
| **A6** | A recipient of published surveillance figures | Arithmetic on the published counts | Re-identification |

A1 is first deliberately. In health systems the insider looking up a neighbour is the most common
real breach, and it is the one that authentication does nothing about.

## The analysis

STRIDE, per trust boundary. "Residual" is what is left after the control, and it is never "none".

### Browser → API

| Threat | | Control | Residual |
|---|---|---|---|
| **S** Forged or replayed token | A3, A4 | RS256 signature, issuer, audience and expiry all validated locally against the realm's published keys, with a 30-second skew; unknown roles in a token are discarded (`app/core/security.py`) | A stolen token is valid until it expires. There is no revocation check — see *Not defended*. |
| **S** A route that forgot its guard | A3 | The permission table is read off the application and every open route must be written down with a reason; the matrix is tested by sending a request for every role a route does not admit ([ADR 0022](adr/0022-the-permission-table-is-read-off-the-api-not-written-beside-it.md)) | Rules a handler decides for itself are outside that check, and rest on the tests beside each feature. |
| **T** A reply re-interpreted as HTML and executed; the API framed to borrow a click | A3 | `Content-Security-Policy: default-src 'none'`, `nosniff`, `frame-ancestors 'none'`, `Referrer-Policy: no-referrer` on every reply including every error (`app/core/headers.py`) | The documentation page loads Swagger UI from a CDN and has a looser policy of its own; `API_DOCS_ENABLED=false` removes it. |
| **R** Access denied afterwards | A1 | Every authenticated request is audited with actor, action, request id, address, agent and outcome, before the response is returned ([ADR 0003](adr/0003-audit-every-authenticated-request.md)) | The log is in the same database as the data. Somebody with database access can edit both. |
| **I** A patient identifier leaking in a URL to the next site, or sitting in a shared cache | A3 | `Referrer-Policy: no-referrer` and `Cache-Control: no-store` | An identifier is still in the user's own history. |
| **D** One caller occupying the only language model | A1, A2, A3 | Sliding-window rate limits on the assistant endpoints, keyed by token subject, and on the public symptom checker, keyed by address (`app/core/limits.py`) | Counted per process: two processes means twice the allowance. No protection against a distributed flood. |
| **E** A signed-in account with no role treated as a colleague | A2, A4 | `require_any_role` refuses it; a test asserts that every guarded route does, with `GET /me` the one declared exception | — |

### Inside the API: authorization beyond the role

| Threat | | Control | Residual |
|---|---|---|---|
| **I** A clinician reading the record of someone not in their care | **A1** | A clinical read needs a care relationship, not merely the doctor role ([ADR 0008](adr/0008-clinical-access-needs-a-care-relationship.md)). Break-the-glass access is possible, requires a written reason, expires, and is listed on its own screen for the administrator | A determined insider can break the glass and give a plausible reason. The control is deterrence and accountability, which is what it is for; nobody reviews the list on a schedule. |
| **I** A patient reading another patient's appointment | A2 | An appointment that is not theirs returns 404, not 403, so the absence of the row and the absence of permission look the same | — |
| **I** Guessing an identifier | A2, A3 | Every identifier is a random UUID; nothing is sequential | An anonymous symptom assessment is readable by whoever holds its identifier. That is deliberate — it is the only way an anonymous caller returns to their own result — and it is why an assessment holds symptoms and a prediction and no identity ([docs/api-surface.md](api-surface.md)). |
| **T** A record altered after the fact | A1 | The clinical record is append-only: a note is superseded or has an addendum, never rewritten ([ADR 0009](adr/0009-clinical-record-is-append-only.md)) | — |

### The AI assistant

The assistant's threats are not the usual ones. It cannot exfiltrate to a third party — there is
no third party — so what is left is what it might *say*, and what might make it say it.

| Threat | | Control | Residual |
|---|---|---|---|
| **T** Text a patient typed instructing the model, and a clinician signing the result | A2 | The model never decides: red-flag rules run before any model and cannot be overridden ([ADR 0012](adr/0012-red-flag-rules-run-before-any-model.md)); an explanation that disagrees with the decision it explains is discarded ([ADR 0018](adr/0018-an-explanation-cannot-change-the-decision-it-explains.md)); the interview's questions come from reviewed rules, not from a model ([ADR 0017](adr/0017-the-model-neither-chooses-nor-words-a-question.md)); an answer that cites nothing is never shown ([ADR 0016](adr/0016-an-answer-is-shown-with-what-it-rests-on.md)); and a clinician signs every drafted note | A drafted summary can still contain injected text. It is shown as a draft, beside the record rows it rests on, and is never an instruction to anything. The defence is that nothing downstream acts on the model's words. |
| **I** A prompt about a patient written into the call log | A1 | Identifiers are removed before anything is written: patterned ones by shape wherever they appear, named ones supplied by the caller that fetched the record (`app/llm/redaction.py`); `LLM_LOG_TEXT=false` keeps neither | Redaction by shape misses an identifier with no shape that the caller did not pass in — an unusual street name in free text. |
| **D** An expensive generation blocking the clinic | A1, A2 | Rate limits, above, and a 120-second timeout on every model call | A single slow generation still occupies the model for its duration. |

### Surveillance and published figures

| Threat | | Control | Residual |
|---|---|---|---|
| **I** Re-identifying a person from published counts | **A6** | There is no link to re-identify *to*: a surveillance row holds a date, an age band, a district and a definitions version, and is written that way ([ADR 0019](adr/0019-a-surveillance-event-carries-no-way-back-to-the-patient.md)). Counts below the minimum are withheld with their reason, and where a total is published with one group missing, the next smallest goes too ([ADR 0020](adr/0020-detection-runs-on-true-counts-and-suppression-happens-on-publication.md)) | Suppression is k-anonymity on one table, not differential privacy. Someone holding **several** published views over overlapping periods can narrow a withheld count by differencing. The complementary-suppression rule closes the one-step case only. |
| **S** Confirming that a known visit was counted | A5 | The link between a visit and its count is a keyed one-way digest whose only power is equality | Somebody holding the repository *and* the digest key *and* a known visit id can confirm a visit was counted. `SURVEILLANCE_DIGEST_KEY` must be set per deployment; the default is documented as development-only. |
| **E** An analyst reaching the clinical record | A1 | The analyst role reaches the surveillance routes and no patient or encounter route; asserted as its own test rather than left to the matrix | — |

### API → PostgreSQL, Keycloak, Ollama

| Threat | | Control | Residual |
|---|---|---|---|
| **T** SQL injection | A3 | Every query is SQLAlchemy Core or ORM with bound parameters; no string-built SQL | — |
| **T** A schema change that is not reviewed | A5 | Alembic is the only way the schema changes; CI applies, rolls back, re-applies and runs `alembic check` against real PostgreSQL | — |
| **T** Reference data changed to alter triage | **A5** | Rules, syndromes, the formulary and the catalogue are versioned files reviewed as data rather than code; the application refuses to start if any is invalid; every decision records the version that produced it | Nothing *cryptographically* binds a file to a review. A change merged to `main` is a change in effect. |
| **I** Credentials in the image or the repository | A3, A5 | Secrets come from the environment; `.env` is not committed; `.env.example` holds placeholders | `docker-compose.yml` has development defaults for the database and Keycloak admin passwords. They are marked development-only and they are weak. A deployment that leaves them is compromised. |

## Not defended

This is the list that matters. Nothing here is hidden behind a control that does not exist.

- **Token revocation.** A stolen access token works until it expires. The API validates tokens
  offline, on purpose — no round trip to Keycloak per request — and so cannot know a session was
  ended. Short token lifetimes are the only mitigation, and they are Keycloak's setting, not the
  API's.
- **A distributed flood.** The rate limits stop one caller and one loop. They count in one
  process's memory. Anything beyond that needs a shared counter and something in front of the
  API, and neither exists.
- **An attacker with database access.** They can read every record and rewrite the audit log that
  would have recorded it. There is no write-once log, no separate audit store and no backup
  integrity check.
- **An attacker who can merge to `main`.** They can change a red-flag rule, and the system will
  apply it and faithfully record which version it applied. Branch protection and review are
  process, not code, and this repository is a solo project.
- **Transport.** Nothing here terminates TLS. `docker compose up` serves plain HTTP on localhost.
  `HTTPS_ONLY=true` makes the API *claim* HTTPS; it does not provide it.
- **Availability generally.** One API process, one database, no replica, no backups, no restore
  test. The clinic-session availability listed above as an asset is asserted, not defended.
- **Key management.** `SURVEILLANCE_DIGEST_KEY` has a development default, no rotation path, and
  rotating it re-counts visits closed after the change.
- **Multi-tenancy.** One clinic. Every row belongs to it. There is no tenant to get wrong and no
  isolation to test.
- **Supply chain beyond known advisories.** CI fails on a dependency with a known vulnerability
  (`pip-audit`, `npm audit`). Nothing checks that a published package is what its author built:
  no lockfile signature verification, no SLSA provenance.
- **Physical and operational security.** Out of scope for a prototype, and named so that "out of
  scope" is a decision somebody wrote down.

## What is checked automatically

A control nobody tests is a paragraph.

| Control | Checked by |
|---|---|
| Every route is guarded or declared open with a reason | `tests/test_api_surface.py` |
| The authorization matrix: every role against every route it may not reach | `tests/test_api_surface.py` |
| No route admits an account with no role | `tests/test_api_surface.py` |
| Rate limits refuse, per caller, and only where declared | `tests/test_hardening.py` |
| Security headers on every reply, including errors | `tests/test_hardening.py` |
| Token validation: signature, issuer, audience, expiry, unknown roles | `tests/test_auth.py` |
| Every authenticated request is audited; query strings never are | `tests/test_auth.py` |
| A clinical read needs a care relationship; break-the-glass is recorded | `tests/test_clinical.py` |
| Small counts are withheld, and so is what would give them away | `tests/test_counts.py` |
| A surveillance row carries nothing that leads back to a patient | `tests/test_surveillance.py` |
| Identifiers are removed from model prompts before they are logged | `tests/test_llm_gateway.py` |
| Dependencies have no known vulnerabilities | CI, on every push |
| The running API, scanned from outside | `.github/workflows/security.yml`, weekly |

## Review

This document is wrong the moment a new endpoint changes what is reachable, which is why the
reachable set is generated rather than described here ([docs/api-surface.md](api-surface.md)).
Re-read it when a new trust boundary appears — a second process, an outbound integration, a
second clinic — because each of those invalidates a row above rather than adding one.

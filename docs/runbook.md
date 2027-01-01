# Runbook

How to run CareSentinel, what to do when it misbehaves, and what to do about the things that are
on a schedule rather than on a request.

**This describes operating the system as built. It is not a clinical deployment guide, because
CareSentinel is not fit to be deployed clinically** — see [the model card](model-card.md) and
[the threat model](threat-model.md) for why. Where a step would be different in a real deployment,
it says so rather than pretending the student version is the answer.

## Starting and stopping

| | Command | What you get |
|---|---|---|
| **On a laptop, no Docker** | `./scripts/run-demo.sh` | SQLite clinic under `.demo/`, API on :8000, web on :5173, a sign-in page at `/demo.html`. Ctrl-C stops everything it started. `--fresh` rebuilds the clinic. |
| **The real stack** | `docker compose up --build` | PostgreSQL, Keycloak, the API and the web app. First start takes a few minutes: it builds images, imports the realm, migrates, and loads the catalogues. |
| **With tracing** | `make up-observability` | The above plus Jaeger on :16686 |
| **Stop, keep data** | `make down` | Containers stop; the database volume stays |
| **Stop, lose data** | `docker compose down -v` | Also removes the volume. This is the only way to reset Keycloak. |
| **API only, reloading** | `make api` | Needs the `db` and `keycloak` containers up |
| **Web only, reloading** | `make web` | Needs the API reachable |

One optional step after the stack is up: `make knowledge` embeds the reference corpus so the
assistant can search it. Without it everything else works and `/assistant/status` reports that
nothing is indexed — which is the correct behaviour, not a degraded one.

## Is it working?

```bash
curl -s localhost:8000/api/v1/health      # {"status":"ok","database":"connected","version":"…"}
curl -s localhost:8000/api/v1/platform    # what is loaded: codes, catalogues, the knowledge index
```

`/health` returns **503 with `"database":"unavailable"`** when it cannot reach the database, and
deliberately does not say why — the reason is in the logs, not in a reply to an anonymous caller.
It is the container health check and the load balancer probe.

In the browser, **System status** (`/system/status`) shows the same thing with the assistant's
state, and is the first screen to open when somebody says "the AI isn't working".

## Reading the logs

Logs are JSON, one object per line, to stdout. Every request logs its method, route template
(`/api/v1/patients/{patient_id}`, not the id), status, duration and a **request id**, which is
echoed in the `X-Request-ID` response header and taken from an incoming one if present.

```bash
docker compose logs -f api | jq 'select(.status_code >= 500)'
docker compose logs api | jq 'select(.request_id == "…")'        # one request end to end
docker compose logs api | jq 'select(.duration_ms > 1000)'       # anything slow
docker compose logs api | jq 'select(.level == "ERROR")'
```

The fields are `level`, `logger`, `message`, `request_id`, and whatever the call passed: a completed
request logs `method`, `route`, `status_code` and `duration_ms` under the message
`request_completed`.

The route template rather than the path is deliberate: a log aggregated by path has one bucket per
patient, which is both useless and a list of which records were read.

`LOG_LEVEL` is a setting; `APP_DEBUG` is not a log level and does not turn on debug logging.

With tracing on (`OTEL_EXPORTER_OTLP_ENDPOINT`), the same request is a trace in Jaeger with its SQL
spans, which is the faster route when the question is "what was it *doing* for 900 ms".

## Migrations

```bash
cd apps/api
.venv/bin/alembic upgrade head          # apply
.venv/bin/alembic current                # where we are
.venv/bin/alembic history --verbose      # what exists
.venv/bin/alembic downgrade -1           # back one, if the migration wrote a downgrade
```

The API container runs `alembic upgrade head` at start when `RUN_MIGRATIONS=1`. In a real
deployment that is the wrong place for it — two containers starting at once both try to migrate —
and it should be a job that runs to completion before the new version starts.

Never edit a migration that has been applied anywhere but your own machine. Write a new one.

## Backup and restore

```bash
# Back up (PostgreSQL in the compose stack)
docker compose exec -T db pg_dump -U caresentinel caresentinel | gzip > backup-$(date +%F).sql.gz

# Restore into an empty database
gunzip -c backup-2027-01-01.sql.gz | docker compose exec -T db psql -U caresentinel caresentinel
```

Three things this does not cover, and a real deployment must:

- **Keycloak's own database.** Users, credentials and the realm live in Keycloak. Losing it means
  nobody can sign in, and a restored clinical database whose users no longer exist still shows
  every audit row against a subject id that resolves to nobody.
- **Encryption.** The dump is plaintext. A backup of a clinical database is the same data as the
  database, which the threat model says explicitly and does not defend
  ([docs/threat-model.md](threat-model.md)).
- **Testing the restore.** An untested backup is a hope. Restore it into a scratch database and run
  `alembic current` and `/health` against it.

The knowledge index and the trained models are **not** in the backup and do not need to be: both
are rebuilt from committed data with `make knowledge` and `make train`.

## Things that run on a schedule, not on a request

### Outbreak detection — daily

```bash
cd apps/api && .venv/bin/python -m scripts.detect          # yesterday, the last complete day
.venv/bin/python -m scripts.detect --on 2027-01-14         # one day
.venv/bin/python -m scripts.detect --from 2026-12-01 --to 2027-01-14   # backfill, oldest first
```

Safe to re-run: an alarm already recorded is left exactly as first written, so running it twice
writes nothing the second time and `detected_at` stays true
([ADR 0021](adr/0021-a-signal-is-a-record-of-what-a-method-said.md)).

**If it has not run for a week**, nothing is lost — run it with `--from` and `--to` to fill the gap,
oldest first. But `detected_at` will say it was detected today, which is the truth and also means
time-to-detection for those days is not measurable any more. That is the cost of a missed run, and
it is why the date range goes forwards.

### Nothing else is scheduled

There is no cleanup job, no retention job and no archival. The audit trail and the signal table
grow monotonically by design. At a clinic's volume that is fine for years; it is stated here so
that nobody assumes something is pruning them.

## When something is wrong

| Symptom | Likely cause | What to do |
|---|---|---|
| `/health` 503, `"database":"unavailable"` | Postgres not up, or credentials wrong | `docker compose ps db`, then `docker compose logs db`. On a laptop, check `DATABASE_URL`. |
| Everything 401 | Keycloak not up, or the API cannot fetch its signing keys | `curl localhost:8080/realms/caresentinel/.well-known/openid-configuration`. Inside Docker the API must use `OIDC_JWKS_URL` with the *container* host, not localhost. |
| Signed in, but 403 everywhere | The token has no realm role | Decode the token; check `realm_access.roles`. A signed-in user with no role reaches `/me` and nothing else, by design ([docs/api-surface.md](api-surface.md)). |
| 429 with `Retry-After` | Rate limit on the assistant or the public symptom checker | Expected. Limits are per process and configurable; see `RATE_LIMIT_*`. |
| `QueuePool limit … reached` | More requests in flight than connections | `DATABASE_POOL_SIZE` and `DATABASE_MAX_OVERFLOW`. A request needs **two** connections, its own and its audit write ([docs/e4-load.md](e4-load.md)). |
| The assistant answers but cites nothing | No knowledge index | `make knowledge`. `/assistant/status` says so. |
| The assistant's wording is stilted and identical every time | No language model installed; `LLM_BACKEND=auto` fell back | Expected on a machine without Ollama. `ollama pull llama3.1:8b` to change it. |
| The forecast is slow on first use | Cold projection cache | Expected, once per distinct history ([ADR 0023](adr/0023-a-cached-answer-is-keyed-on-the-data-it-was-computed-from.md)). |
| Surveillance charts are empty | No counted presentations yet | Counts are written when a coded visit is completed or a triage is decided. `scripts/seed_surveillance.py --days 365` for a demonstration history, which labels itself as generated. |
| A browser test fails only in CI | Usually a port already in use, or stale `.auth` keys | `./scripts/run-e2e.sh` regenerates the keys each run; locally, check nothing is on 8000, 8099 or 5173. |

### Getting a user unstuck

There is no admin UI for users: Keycloak owns them. Roles are realm roles, granted in the Keycloak
admin console, and take effect on the user's **next token** — not immediately. A user who has just
been granted a role must sign out and in again.

**There is no token revocation.** A token stays valid until it expires, and removing a role or
disabling a user does not invalidate one already issued. This is in the threat model as an
undefended residual risk, not as an oversight. If a token must be stopped now, the only lever is to
stop the API.

### Emergency access

A doctor outside a patient's care team can break the glass with a written reason. Every grant is
recorded and visible to the clinic admin at **Emergency access**. Nothing expires it automatically.
Reviewing that list is an operational task that belongs to a person, and no part of the system will
remind anybody to do it.

## Upgrading

1. Read the diff of `alembic/versions` — a migration is the only part that cannot be rolled back by
   redeploying the previous image.
2. `docker compose build`.
3. Back up the database (above), and **verify the backup restores** before continuing.
4. `docker compose up -d`, then `curl /health` and `/platform`.
5. Watch the logs for 500s for a few minutes: `docker compose logs -f api | jq 'select(.status_code >= 500)'`.

Rolling back means redeploying the previous image **and** the database being compatible with it,
which a migration may have made false. Rolling back past a migration is not supported here; the
honest mitigation is to keep migrations additive.

## What this runbook cannot tell you

Nothing in it has been exercised on a real deployment. There is no production, no on-call, no
monitoring beyond the logs and traces described above, and no alerting at all: nothing pages
anybody when `/health` starts failing. The failure modes above come from the tests, from E4's load
runs and from development, which is a narrower set of experiences than operating a system
generates.

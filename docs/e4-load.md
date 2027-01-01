# E4: what the API costs to call

The other experiments ask whether CareSentinel is right. This one asks whether it is usable.
A waiting-room board that takes two seconds to refresh is wrong in a way no accuracy figure shows.

It found two things, and both were fixed rather than reported: an endpoint spending 94% of its
time recomputing an answer that could not have changed, and a connection pool that ran out under
load and failed requests instead of queueing them.

## How it is measured

```bash
./scripts/run-load.sh --concurrency 10 --seconds 30     # the recorded run
./scripts/run-load.sh --concurrency 40 --seconds 30 --report docs/experiments/e4-load-busy.json
```

`scripts/run-load.sh` mirrors `scripts/run-e2e.sh`: a temporary SQLite database with the demo
clinic, throwaway signing keys, everything stopped on exit. The load figures are measured against
the same arrangement the browser tests run against, so the two cannot quietly differ.

Fifteen endpoints are called in rotation, each worker starting at a different point in the
rotation so the load stays mixed rather than becoming a series of single-endpoint bursts wearing
the costume of a mixed one. The scenarios are the clinic's real traffic — the waiting-room board a
receptionist leaves open, a patient search, a record being read, a patient's own timeline, the
analyst's series and forecast — and the identifiers they need are discovered from the seeded
clinic at startup, so no scenario is measuring a 404.

Recorded in [`docs/experiments/e4-load.json`](experiments/e4-load.json) and
[`e4-load-busy.json`](experiments/e4-load-busy.json).

### What the numbers do and do not mean

- **Latency is measured at the client**, so it includes serialisation, the loopback, the
  middleware, the audit write and the query. That is the figure a user feels.
- **Percentiles, not averages**, by nearest rank on the sorted sample. A mean hides exactly the
  requests worth knowing about. With ~630 samples per endpoint the p99 is six observations; it is
  reported and not leaned on.
- **Concurrency is requests in flight, not users.** A person reading a screen makes a request every
  few seconds at most, so ten in flight is a busy morning in a small clinic. Forty is four times
  that, and is there to show the shape of the degradation rather than to find a breaking point —
  a breaking point on a laptop running the database, the API and the load generator at once would
  be a measurement of the laptop.
- **SQLite, not PostgreSQL.** A deployment runs PostgreSQL; this runs the development database,
  on the same machine as everything else. The absolute numbers are therefore a lower bound on
  query cost and an upper bound on network cost, and the comparison *between* endpoints — which
  is what the experiment is for — holds either way.
- **The language model is stubbed.** Tokens per second on the M3 needs Ollama installed, and is
  the one part of E4 still outstanding. The AI endpoints are excluded from the rotation for the
  same reason: measuring the stub would put a number in a results table that describes nothing.

## The recorded run: 10 in flight, 30 seconds

9,466 requests, 315 per second, no errors and no refusals.

| Endpoint | p50 | p95 | p99 | max |
|---|---:|---:|---:|---:|
| `GET /health` | 6.7 | 9.6 | 11.1 | 46.7 |
| `GET /platform` | 9.0 | 12.9 | 45.3 | 54.8 |
| `GET /me` | 14.1 | 19.5 | 33.2 | 57.7 |
| `GET /patients/{id}` | 16.3 | 21.8 | 26.8 | 58.0 |
| `GET /symptoms` | 18.2 | 24.1 | 28.0 | 60.4 |
| `GET /practitioners` | 18.6 | 24.7 | 54.7 | 59.8 |
| `GET /patients?search=` | 28.1 | 35.0 | 45.8 | 72.5 |
| `GET /encounters/{id}` | 29.7 | 38.3 | 68.5 | 75.1 |
| `GET /audit-events` | 32.3 | 42.1 | 72.3 | 77.5 |
| `GET /queue` | 36.1 | 46.4 | 79.2 | 91.0 |
| `GET /surveillance/counts` | 40.7 | 69.6 | 86.0 | 95.9 |
| `GET /patients/{id}/clinical-summary` | 41.8 | 53.1 | 85.4 | 89.1 |
| `GET /patients/{id}/timeline` | 42.6 | 55.6 | 83.6 | 88.9 |
| `GET /surveillance/forecast` (Poisson) | 64.3 | 89.4 | 112.9 | 132.7 |
| `GET /surveillance/forecast` (seasonal naive) | 65.6 | 91.7 | 115.2 | 120.2 |

Milliseconds. Resident memory 256 MiB; 66 seconds of CPU for 30 seconds of wall clock, which on
an 8-core machine is a little over two cores busy.

Every endpoint answers inside 120 ms at the 99th percentile. The spread across the table is the
work each does and not noise: `/health` touches nothing, `/patients/{id}` is one row,
`/clinical-summary` assembles problems, medicines, allergies and vitals, and the forecast reads
180 days of counts.

## The first finding: an endpoint that recomputed its own history

The first run looked like this:

| | p50 | p95 | p99 |
|---|---:|---:|---:|
| Everything else | 5–23 | 11–78 | 13–90 |
| `GET /surveillance/forecast` | **951** | **996** | **1017** |

A second, where nothing else took a tenth of that — and a suspiciously tight distribution, which
is the signature of a fixed cost rather than of contention.

It was not the forecast. One Poisson fit takes 1.5 ms. It was the **backtest**: the accuracy
figure beside the forecast — "mean absolute error 2.7 over 22 origins" — is produced by walking an
origin forward through 180 days and refitting the model at every step. Roughly twenty fits, redone
for every request, to answer a question about the history rather than about the request.

Halving the concurrency halved the time (362 ms at 4 in flight), confirming CPU contention on top
of the fixed cost: the fits are synchronous work in a thread pool, and several analysts asking at
once queued behind each other.

**The fix is a cache keyed on the series itself**, not on a syndrome and a date. That is what
makes it impossible to serve a stale answer: a count corrected this afternoon changes the series,
which changes the key, and nothing has to remember to clear anything. Keying it on "the last 180
days of influenza-like illness" would have been smaller and would have needed an invalidation
rule — the kind of rule that is correct until somebody backfills a day.

Written down as [ADR 0023](adr/0023-a-cached-answer-is-keyed-on-the-data-it-was-computed-from.md).

| | Before | After |
|---|---:|---:|
| Forecast p50 | 951 ms | 64 ms |
| Forecast p99 | 1017 ms | 113 ms |
| Whole-system throughput | 117 req/s | 315 req/s |
| CPU for 20 s of load | 3 min 02 s | 50 s |

The endpoint is 15 times faster and **the whole system is 2.7 times faster**, because one endpoint
was taking CPU from every other one. The Poisson and seasonal-naive forecasts now cost the same,
which is the right result: both are dominated by reading 180 days of counts, which is what they
genuinely have to do.

Some endpoints got *slower* in absolute terms between the two runs — the waiting-room board went
from 16 ms to 36 ms at the median. That is not a regression. The system is serving 2.7 times the
requests in the same time, so each one waits behind more work. The figure to read is that nothing
exceeds 120 ms at the 99th percentile while doing four times the throughput.

## The second finding: a pool that failed instead of queueing

At 40 in flight the first attempt did not produce a table. It produced this:

```
sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached,
connection timed out, timeout 30.00
```

Every endpoint here is a synchronous function, so Starlette runs it in a worker thread — 40 of
them by default — and each holds a database connection for the whole request. The pool held
SQLAlchemy's default 15. Past that, requests waited 30 seconds for a connection and then failed.
Failing after 30 seconds is the worst of both: the user waits *and* gets nothing.

Raising the pool to 20 and capping the request threads to match did not fix it, and the traceback
said why: the writes that were timing out were the **audit events**. The middleware writes one for
every authenticated request, on a second connection, *while the request's own session is still
open*. **A request in flight needs two connections, not one.** Twenty requests in flight need
forty.

The fix is to say so, in configuration that cannot drift:

- `DATABASE_POOL_SIZE` (20) is also the number of request threads, set in the application's
  lifespan. The queue therefore forms in front of the threads, where waiting is cheap and fair,
  rather than in front of the pool, where waiting ends in a 500.
- `DATABASE_MAX_OVERFLOW` (20) is the room for each in-flight request's audit write. A settings
  validator **refuses to start** if it is smaller than the pool size, with the reason in the
  error message, so nobody tunes one number and breaks the other.
- `DATABASE_POOL_TIMEOUT_SECONDS` is 10 rather than 30: a caller who cannot be served would
  rather be told now.

### 40 in flight, after the fix

8,258 requests, 274 per second, **no errors**. The median roughly quadruples and the 99th
percentile stays under 520 ms for thirteen of the fifteen endpoints. Throughput is slightly
*lower* than at 10 in flight (274 vs 315 per second), which is the expected shape for a saturated
server: the extra arrivals queue rather than adding work, and the cost of having more of them
waiting is paid in context switching.

That is a system that degrades instead of breaking, which is the property worth having and the one
it did not have an hour earlier.

## What is still not measured

- **Tokens per second on the M3**, and the AI endpoints generally. Both need Ollama installed.
- **PostgreSQL.** Every figure here is SQLite. The pool arithmetic above matters more with
  PostgreSQL, not less, since its connections are not free.
- **More than one API process.** One process is what `docker compose up` starts. The rate limits
  are per process ([`app/core/limits.py`](../apps/api/app/core/limits.py)) and the pool arithmetic
  is per process, and neither has been checked against two.
- **A long run.** Thirty seconds finds contention; it does not find a leak, a slow index or a
  cache that grows without bound.
- **Writes.** Every scenario reads. Booking, prescribing and recording results are the paths that
  contend for SQLite's single writer, and they are the ones a write-heavy load test should aim at.

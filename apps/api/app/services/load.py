"""E4: what the API costs to call, measured rather than estimated.

The other experiments ask whether the system is *right*. This one asks whether it is usable: a
waiting-room board that takes two seconds to refresh is wrong in a way no accuracy figure shows.

**What a number here means.** Latency is measured at the client, so it includes serialisation,
the network loopback, the middleware, the audit write and the query. That is the figure a user
feels, and it is the reason the breakdown is per endpoint rather than per layer: the point is not
to attribute the milliseconds but to find the endpoints that are slow enough to matter.

**Percentiles, not averages.** A mean latency hides exactly the requests worth knowing about. The
p95 is reported because it is roughly "the slowest thing a user notices in a session", and p99
because a clinic makes enough requests an hour to meet it several times. They are computed by
nearest-rank on the sorted sample, which needs no interpolation and no assumption about the shape
of the distribution — and with a few hundred samples per endpoint the p99 is one or two
observations, so it is reported and not leaned on.

**Concurrency is arrivals, not users.** `concurrency` is how many requests are in flight at once,
which is not how many people are using the clinic: a person reading a screen generates a request
every few seconds at most. Ten in flight is a busy morning in a small clinic, and the load this
is run at is chosen to be well past that rather than to find a breaking point — a breaking point
on a laptop running the database, the API and the load generator at once would measure the
laptop.
"""

from __future__ import annotations

import asyncio
import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

#: A request that is refused for being too frequent is a success of the rate limiter, not a
#: failure of the endpoint, and is counted separately from both.
TOO_MANY_REQUESTS = 429


@dataclass(frozen=True)
class Call:
    """One request to make, repeatedly."""

    name: str
    method: str
    path: str
    #: Which demo role's token to send. None sends no token at all.
    role: str | None = None
    body: dict[str, Any] | None = None
    #: What the endpoint answers when it is working. A 404 from a seeded record is a broken
    #: scenario, not a slow one, and must not be averaged into a latency figure.
    expect: int = 200


@dataclass
class Samples:
    """Every observation for one call, and what they add up to."""

    call: Call
    latencies_ms: list[float] = field(default_factory=list)
    statuses: dict[int, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def record(self, status: int, latency_ms: float) -> None:
        self.statuses[status] = self.statuses.get(status, 0) + 1
        # A refusal is not work the endpoint did, so its latency would flatter every percentile.
        if status != TOO_MANY_REQUESTS:
            self.latencies_ms.append(latency_ms)

    @property
    def requests(self) -> int:
        return sum(self.statuses.values()) + len(self.errors)

    @property
    def refused(self) -> int:
        return self.statuses.get(TOO_MANY_REQUESTS, 0)

    @property
    def unexpected(self) -> int:
        """Replies that were neither what the endpoint promises nor a rate-limit refusal."""
        return sum(
            count for status, count in self.statuses.items() if status not in (self.call.expect, TOO_MANY_REQUESTS)
        )


def percentile(values: Sequence[float], fraction: float) -> float:
    """The nearest-rank percentile of `values`, which must not be empty.

    Nearest rank rather than interpolation: with a few hundred samples an interpolated p99 is a
    number between two observations that nothing actually took, and the rank is what "the slowest
    one in a hundred" means.
    """
    if not values:
        raise ValueError("A percentile of nothing is not a number")
    ordered = sorted(values)
    rank = max(1, min(len(ordered), int(fraction * len(ordered) + 0.999999)))
    return ordered[rank - 1]


@dataclass(frozen=True)
class Timing:
    """The summary published for one call."""

    name: str
    method: str
    path: str
    requests: int
    refused: int
    unexpected: int
    errors: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    slowest_ms: float
    mean_ms: float

    @classmethod
    def of(cls, samples: Samples) -> Timing:
        latencies = samples.latencies_ms or [float("nan")]
        return cls(
            name=samples.call.name,
            method=samples.call.method,
            path=samples.call.path,
            requests=samples.requests,
            refused=samples.refused,
            unexpected=samples.unexpected,
            errors=len(samples.errors),
            p50_ms=round(percentile(latencies, 0.50), 1),
            p95_ms=round(percentile(latencies, 0.95), 1),
            p99_ms=round(percentile(latencies, 0.99), 1),
            slowest_ms=round(max(latencies), 1),
            mean_ms=round(statistics.fmean(latencies), 1),
        )


@dataclass(frozen=True)
class Run:
    """One whole measurement."""

    concurrency: int
    seconds: float
    requests: int
    requests_per_second: float
    timings: tuple[Timing, ...]

    def table(self) -> str:
        header = (
            f"{'Endpoint':34} {'n':>6} {'p50':>8} {'p95':>8} {'p99':>8} {'max':>8} {'429':>5} {'bad':>5}\n" + "-" * 94
        )
        rows = [
            f"{timing.name:34} {timing.requests:6d} {timing.p50_ms:8.1f} {timing.p95_ms:8.1f} "
            f"{timing.p99_ms:8.1f} {timing.slowest_ms:8.1f} {timing.refused:5d} "
            f"{timing.unexpected + timing.errors:5d}"
            for timing in self.timings
        ]
        return "\n".join(
            [
                f"{self.requests} requests in {self.seconds:.1f}s at concurrency {self.concurrency} "
                f"({self.requests_per_second:.0f}/s). Latency in milliseconds.",
                "",
                header,
                *rows,
            ]
        )

    def as_report(self) -> dict[str, Any]:
        return {
            "concurrency": self.concurrency,
            "seconds": round(self.seconds, 2),
            "requests": self.requests,
            "requests_per_second": round(self.requests_per_second, 1),
            "endpoints": [
                {
                    "name": timing.name,
                    "method": timing.method,
                    "path": timing.path,
                    "requests": timing.requests,
                    "refused": timing.refused,
                    "unexpected": timing.unexpected,
                    "errors": timing.errors,
                    "p50_ms": timing.p50_ms,
                    "p95_ms": timing.p95_ms,
                    "p99_ms": timing.p99_ms,
                    "slowest_ms": timing.slowest_ms,
                    "mean_ms": timing.mean_ms,
                }
                for timing in self.timings
            ],
        }


async def _worker(
    client: httpx.AsyncClient,
    calls: Sequence[tuple[Call, Samples, dict[str, str]]],
    until: float,
    index: int,
) -> None:
    """Issue requests in rotation until `until`, starting at a different call per worker.

    Starting each worker at a different point in the rotation keeps the load mixed: otherwise
    every worker hits the same endpoint at the same moment and the measurement is a series of
    single-endpoint bursts wearing the costume of a mixed one.
    """
    position = index % len(calls)
    while time.monotonic() < until:
        call, samples, headers = calls[position]
        position = (position + 1) % len(calls)
        started = time.perf_counter()
        try:
            response = await client.request(call.method, call.path, json=call.body, headers=headers)
        except httpx.HTTPError as error:
            samples.errors.append(f"{type(error).__name__}: {error}")
            continue
        samples.record(response.status_code, (time.perf_counter() - started) * 1000)


async def measure(
    base_url: str,
    calls: Sequence[Call],
    tokens: dict[str, str],
    *,
    concurrency: int = 10,
    seconds: float = 20.0,
    warmup_seconds: float = 2.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Run:
    """Run `calls` in rotation at `concurrency` for `seconds`, and summarise.

    A warm-up pass runs first and is thrown away. The first call to each endpoint pays for an
    import, a prepared statement, a connection and a cold page cache, and including it reports
    the cost of starting the server as though it were the cost of using it.

    `transport` is for the tests, which run this against an in-process application rather than
    over a socket: a load test whose client is a stub would not notice if it stopped sending
    requests, so the runner itself is exercised for real and only the wire is replaced.
    """
    prepared = [(call, Samples(call), _headers(call, tokens)) for call in calls]
    limits = httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency * 2)
    async with httpx.AsyncClient(base_url=base_url, timeout=30.0, limits=limits, transport=transport) as client:
        if warmup_seconds > 0:
            discard = [(call, Samples(call), headers) for call, _, headers in prepared]
            await _run(client, discard, concurrency, warmup_seconds)
        elapsed = await _run(client, prepared, concurrency, seconds)

    timings = tuple(Timing.of(samples) for _, samples, _ in prepared)
    total = sum(timing.requests for timing in timings)
    return Run(
        concurrency=concurrency,
        seconds=elapsed,
        requests=total,
        requests_per_second=total / elapsed if elapsed else 0.0,
        timings=timings,
    )


async def _run(
    client: httpx.AsyncClient,
    prepared: Sequence[tuple[Call, Samples, dict[str, str]]],
    concurrency: int,
    seconds: float,
) -> float:
    started = time.monotonic()
    until = started + seconds
    await asyncio.gather(*(_worker(client, prepared, until, index) for index in range(concurrency)))
    return time.monotonic() - started


def _headers(call: Call, tokens: dict[str, str]) -> dict[str, str]:
    if call.role is None:
        return {}
    if call.role not in tokens:
        raise KeyError(f"No token for role {call.role!r}; scenario {call.name!r} cannot run")
    return {"Authorization": f"Bearer {tokens[call.role]}"}

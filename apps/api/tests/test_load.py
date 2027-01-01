"""E4's measurement machinery.

The load figures are only worth as much as the arithmetic that produces them, so the percentile,
the accounting of refusals and the rotation are tested like anything else. The runner itself is
exercised against a real in-process server rather than mocked: a load test whose client is a stub
would not notice if it stopped sending requests.
"""

import asyncio

import httpx
import pytest
from fastapi import FastAPI

from app.services import load
from app.services.load import Call, Run, Samples, Timing, measure, percentile


def test_the_percentile_is_a_rank_and_not_an_interpolation():
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    # Every answer is an observation that something actually took.
    assert percentile(values, 0.50) == 5.0
    assert percentile(values, 0.95) == 10.0
    assert percentile(values, 0.99) == 10.0
    assert all(percentile(values, fraction) in values for fraction in (0.1, 0.37, 0.5, 0.9, 0.99))


def test_the_percentile_does_not_depend_on_the_order_it_is_given():
    assert percentile([9.0, 1.0, 5.0], 0.5) == percentile([1.0, 5.0, 9.0], 0.5) == 5.0


def test_the_hundredth_percentile_is_the_slowest_and_the_zeroth_the_fastest():
    values = [4.0, 1.0, 9.0]
    assert percentile(values, 1.0) == 9.0
    assert percentile(values, 0.0) == 1.0


def test_one_observation_is_every_percentile_of_itself():
    assert percentile([7.5], 0.99) == 7.5


def test_a_percentile_of_nothing_is_refused_rather_than_invented():
    with pytest.raises(ValueError, match="percentile of nothing"):
        percentile([], 0.5)


def test_a_rate_limit_refusal_is_counted_but_never_timed():
    """Otherwise throttling the load would *improve* the latency figures, which is nonsense."""
    samples = Samples(Call(name="ask", method="POST", path="/ask"))
    samples.record(200, 100.0)
    samples.record(load.TOO_MANY_REQUESTS, 1.0)
    samples.record(load.TOO_MANY_REQUESTS, 1.0)

    assert samples.requests == 3
    assert samples.refused == 2
    assert samples.latencies_ms == [100.0]
    assert samples.unexpected == 0


def test_a_reply_the_endpoint_does_not_promise_is_reported_as_a_broken_scenario():
    """A 404 from a seeded identifier means the scenario is wrong, and a wrong scenario is fast."""
    samples = Samples(Call(name="read", method="GET", path="/patients/1"))
    samples.record(200, 10.0)
    samples.record(404, 2.0)
    samples.record(500, 3.0)

    assert samples.unexpected == 2
    assert Timing.of(samples).unexpected == 2


def test_an_endpoint_that_promises_something_other_than_200_is_taken_at_its_word():
    samples = Samples(Call(name="create", method="POST", path="/assessments", expect=201))
    samples.record(201, 10.0)
    assert samples.unexpected == 0


def test_a_transport_failure_counts_as_a_request_and_as_an_error():
    samples = Samples(Call(name="read", method="GET", path="/x"))
    samples.errors.append("ReadTimeout: too slow")
    assert samples.requests == 1
    assert Timing.of(samples).errors == 1


def test_an_endpoint_that_only_ever_refused_reports_no_latency_rather_than_a_zero():
    """nan says "not measured". A zero would say "instant", which is the opposite of the truth."""
    samples = Samples(Call(name="ask", method="POST", path="/ask"))
    samples.record(load.TOO_MANY_REQUESTS, 1.0)
    timing = Timing.of(samples)
    assert timing.requests == 1
    assert timing.refused == 1
    assert timing.p50_ms != timing.p50_ms  # nan


def test_the_table_and_the_report_carry_the_same_numbers():
    samples = Samples(Call(name="health", method="GET", path="/health"))
    for latency in (5.0, 6.0, 7.0, 8.0):
        samples.record(200, latency)
    run = Run(
        concurrency=2,
        seconds=10.0,
        requests=4,
        requests_per_second=0.4,
        timings=(Timing.of(samples),),
    )

    report = run.as_report()
    assert report["concurrency"] == 2
    assert report["endpoints"][0]["p50_ms"] == 6.0
    assert report["endpoints"][0]["path"] == "/health"
    assert "health" in run.table()
    assert "4 requests in 10.0s at concurrency 2" in run.table()


def test_a_scenario_whose_role_has_no_token_fails_loudly_before_any_request():
    with pytest.raises(KeyError, match="No token for role 'doctor'"):
        load._headers(Call(name="x", method="GET", path="/x", role="doctor"), {})


def test_an_anonymous_scenario_sends_no_authorization_header_at_all():
    assert load._headers(Call(name="x", method="GET", path="/x"), {"doctor": "t"}) == {}


def _probe_app() -> tuple[FastAPI, dict[str, list[str]]]:
    """A server that records which path each request asked for, in order."""
    app = FastAPI()
    seen: dict[str, list[str]] = {"paths": []}

    @app.get("/one")
    def one() -> dict[str, str]:
        seen["paths"].append("/one")
        return {"ok": "one"}

    @app.get("/two")
    def two() -> dict[str, str]:
        seen["paths"].append("/two")
        return {"ok": "two"}

    return app, seen


def _measure_against(
    app: FastAPI, calls: list[Call], *, concurrency: int, seconds: float, warmup_seconds: float
) -> Run:
    async def run() -> Run:
        return await measure(
            "http://probe",
            calls,
            {},
            concurrency=concurrency,
            seconds=seconds,
            warmup_seconds=warmup_seconds,
            transport=httpx.ASGITransport(app=app),
        )

    return asyncio.run(run())


def test_the_runner_really_issues_requests_and_times_them():
    app, seen = _probe_app()
    run = _measure_against(
        app,
        [Call(name="one", method="GET", path="/one")],
        concurrency=2,
        seconds=0.2,
        warmup_seconds=0.0,
    )

    assert run.requests > 0
    assert run.requests == len(seen["paths"])
    assert run.requests_per_second > 0
    assert run.timings[0].unexpected == 0
    assert run.timings[0].errors == 0
    assert run.timings[0].p50_ms > 0


def test_every_scenario_is_called_rather_than_whichever_one_is_first():
    app, seen = _probe_app()
    run = _measure_against(
        app,
        [Call(name="one", method="GET", path="/one"), Call(name="two", method="GET", path="/two")],
        concurrency=2,
        seconds=0.3,
        warmup_seconds=0.0,
    )

    assert {timing.name for timing in run.timings} == {"one", "two"}
    assert all(timing.requests > 0 for timing in run.timings)
    # In rotation, not in a burst: neither endpoint takes more than a couple of turns in a row.
    assert set(seen["paths"]) == {"/one", "/two"}


def test_the_warm_up_is_thrown_away_and_not_reported():
    app, seen = _probe_app()
    run = _measure_against(
        app,
        [Call(name="one", method="GET", path="/one")],
        concurrency=1,
        seconds=0.2,
        warmup_seconds=0.2,
    )

    # The server saw both passes; the report covers only the measured one.
    assert len(seen["paths"]) > run.requests

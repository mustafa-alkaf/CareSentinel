"""Short-range forecasting, and how honest it is about being wrong."""

from datetime import date, timedelta

import pytest

from app.services.detection import Observation
from app.services.forecast import (
    LEAST_HISTORY,
    MAX_HORIZON,
    Method,
    NotEnoughHistory,
    backtest,
    forecast,
)
from app.services.simulation import Baseline, Outbreak, Shape, series_of, simulate
from tests.clinic_support import API, bearer
from tests.test_counts import event, write
from tests.test_signals import quiet_weeks

START = date(2026, 1, 5)  # a Monday


def _series(counts: list[int]) -> list[Observation]:
    """A series with exactly these counts, so a test can change one day and nothing else."""
    return [Observation(on=START + timedelta(days=index), count=count) for index, count in enumerate(counts)]


def generated(days: int = 150, *, mean: float = 12.0, seed: int = 5, **extra) -> list[Observation]:
    return series_of(simulate(days=days, baseline=Baseline(daily_mean=mean), seed=seed, **extra), starting=START)


@pytest.fixture
def analyst(make_token):
    return bearer(make_token(roles=["public_health_analyst"], subject="kc-analyst"))


# --- What it will not do ------------------------------------------------------------------


def test_too_little_history_is_refused_and_not_guessed():
    with pytest.raises(NotEnoughHistory, match="are needed"):
        forecast(generated(LEAST_HISTORY - 1))


@pytest.mark.parametrize("horizon", [0, -1, MAX_HORIZON + 1])
def test_an_impossible_horizon_is_refused(horizon):
    with pytest.raises(ValueError, match="horizon"):
        forecast(generated(), horizon=horizon)


# --- The forecast ------------------------------------------------------------------


@pytest.mark.parametrize("method", list(Method))
def test_a_forecast_covers_the_days_after_the_last_one_observed(method):
    series = generated()

    made = forecast(series, horizon=5, method=method)

    assert [day.on for day in made.days] == [series[-1].on + timedelta(days=step) for step in range(1, 6)]
    assert made.history == len(series)
    assert made.method is method


@pytest.mark.parametrize("method", list(Method))
def test_the_interval_contains_the_central_forecast(method):
    made = forecast(generated(), horizon=MAX_HORIZON, method=method)

    for day in made.days:
        assert day.lower <= day.expected <= day.upper
        assert day.lower >= 0


@pytest.mark.parametrize("method", list(Method))
def test_a_forecast_of_a_settled_series_lands_near_its_mean(method):
    """Twelve a day, flat week: the forecast should be about twelve, whichever method is used."""
    series = series_of(
        simulate(days=150, baseline=Baseline(daily_mean=12.0, weekday=(1.0,) * 7), seed=3),
        starting=START,
    )

    made = forecast(series, horizon=7, method=method)

    assert 9.0 < made.total / 7 < 15.0


@pytest.mark.parametrize("method", list(Method))
def test_both_methods_know_a_clinic_is_quiet_at_the_weekend(method):
    """The weekday pattern is the one thing a short-range forecast must not miss."""
    series = generated()

    made = forecast(series, horizon=MAX_HORIZON, method=method)

    weekdays = [day.expected for day in made.days if day.on.weekday() < 5]
    weekend = [day.expected for day in made.days if day.on.weekday() >= 5]
    assert min(weekdays) > max(weekend)


def test_the_fitted_model_forecasts_a_settled_series_no_worse_than_the_weekday_means():
    series = generated()

    fitted = backtest(series, horizon=7, method=Method.POISSON)
    naive = backtest(series, horizon=7, method=Method.SEASONAL_NAIVE)

    assert fitted.mean_absolute_error <= naive.mean_absolute_error


def test_the_log_link_buys_nothing_against_a_linearly_growing_clinic():
    """Worth recording, because it was expected to win. A Poisson regression with a log link
    assumes growth is *multiplicative*; a clinic whose attendance climbs by a fixed number of
    people a week is not that, and over five months the fitted trend ends up a little behind the
    plain weekday means rather than ahead of them. The model is not wrong, its growth curve is —
    and either number is within a few per cent of the other, so neither is worth preferring here
    on the strength of its machinery."""
    series = series_of(
        simulate(
            days=150,
            baseline=Baseline(daily_mean=8.0, weekday=(1.0,) * 7, trend_per_day=0.006),
            seed=4,
        ),
        starting=START,
    )

    fitted = forecast(series, horizon=MAX_HORIZON, method=Method.POISSON).total
    naive = forecast(series, horizon=MAX_HORIZON, method=Method.SEASONAL_NAIVE).total

    assert abs(fitted - naive) / naive < 0.05


# --- Measured on days it had not seen ----------------------------------------------------


@pytest.mark.parametrize("method", list(Method))
def test_the_backtest_forecasts_only_from_what_came_before_each_origin(method):
    measured = backtest(generated(), horizon=7, method=method)

    assert measured.origins > 5
    assert measured.mean_absolute_error > 0
    assert measured.root_mean_square_error >= measured.mean_absolute_error
    assert 0.0 <= measured.coverage <= 1.0


def test_the_interval_is_reported_against_the_coverage_it_claims():
    """The interval leaves out parameter uncertainty, so what matters is what it achieved."""
    measured = backtest(generated(), horizon=7)

    assert measured.claimed == 0.9
    assert measured.coverage > 0.75, "nominally 90%; a long way below that would be a broken interval"
    assert "claimed_coverage" in measured.as_dict()


def test_a_series_too_short_to_hold_any_of_it_back_is_refused():
    with pytest.raises(NotEnoughHistory):
        backtest(generated(LEAST_HISTORY + 2), horizon=7)


def test_an_outbreak_in_the_history_makes_the_forecast_worse_which_is_the_point():
    """A forecast is a picture of an uneventful continuation. Feed it an eventful one and it is
    wrong — which is exactly why the interval doubles as something to hold a week against."""
    quiet = backtest(generated(), horizon=7)
    disturbed = backtest(
        generated(outbreak=Outbreak(starting_day=100, days=21, shape=Shape.EPIDEMIC, magnitude=2.0)),
        horizon=7,
    )

    assert disturbed.mean_absolute_error > quiet.mean_absolute_error
    assert disturbed.coverage < quiet.coverage


# --- Through the API ------------------------------------------------------------------


def test_an_analyst_is_given_the_forecast_and_how_wrong_it_has_been(client, db_session, analyst):
    today = date(2027, 2, 15)
    quiet_weeks(db_session, until=today, daily=12, days=140)
    db_session.commit()

    response = client.get(
        f"{API}/surveillance/forecast",
        params={"horizon": 7, "ending": today.isoformat()},
        headers=analyst,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["days"]) == 7
    assert body["days"][0]["expected"] is not None
    assert body["days"][0]["lower"] <= body["days"][0]["expected"] <= body["days"][0]["upper"]
    assert body["accuracy"]["origins"] > 0
    assert body["accuracy"]["coverage"] <= 1.0
    assert "not a prediction" in body["notice"]
    assert body["history"] >= 28


def test_a_forecast_below_the_publishable_minimum_is_withheld_like_a_count(client, db_session, analyst):
    """An expected count of two is a small count by another name, and is treated as one."""
    today = date(2027, 2, 15)
    quiet_weeks(db_session, until=today, daily=2, days=140)
    db_session.commit()

    response = client.get(
        f"{API}/surveillance/forecast",
        params={"ending": today.isoformat()},
        headers=analyst,
    )

    assert response.status_code == 200, response.text
    days = response.json()["days"]
    assert all(day["expected"] is None for day in days)
    assert all("minimum" in (day["withheld"] or "") for day in days)


def test_a_clinic_with_no_history_is_told_so_rather_than_given_a_number(client, db_session, analyst):
    today = date(2027, 2, 15)
    write(db_session, *[event(today) for _ in range(20)])
    db_session.commit()

    response = client.get(
        f"{API}/surveillance/forecast",
        params={"ending": today.isoformat()},
        headers=analyst,
    )

    assert response.status_code == 422
    assert "needed" in response.json()["detail"]


def test_the_forecast_is_not_public_and_not_for_clinicians(client, staff):
    assert client.get(f"{API}/surveillance/forecast").status_code == 401
    assert client.get(f"{API}/surveillance/forecast", headers=staff["doctor"]).status_code == 403


def test_an_unknown_syndrome_is_a_404(client, analyst):
    response = client.get(f"{API}/surveillance/forecast", params={"syndrome": "plague"}, headers=analyst)

    assert response.status_code == 404


# --- Reusing a fit -------------------------------------------------------------------------
# E4 found the forecast endpoint spending most of its time re-fitting the model at twenty
# backtest origins on every request. These check that reusing the answer is both faster and
# impossible to serve stale.


def test_the_same_history_is_only_fitted_once():
    from app.services.forecast import forget_projections, projection, projection_statistics

    forget_projections()
    series = _series([12, 9, 14, 11, 13, 5, 4] * 12)
    first = projection(series, horizon=7)
    again = projection(series, horizon=7)

    assert again is first, "a second ask for the same history refitted the model"
    statistics = projection_statistics()
    assert (statistics["hits"], statistics["misses"]) == (1, 1)


def test_a_changed_count_is_a_different_history_and_is_fitted_again():
    """The cache is keyed on the series, so a correction cannot be served from before it.

    This is the property the design rests on: nothing has to remember to clear anything, because
    a count corrected this afternoon produces a different key this afternoon.
    """
    from app.services.forecast import forget_projections, projection, projection_statistics

    forget_projections()
    counts = [12, 9, 14, 11, 13, 5, 4] * 12
    before = projection(_series(counts), horizon=7)

    counts[-8] += 30  # yesterday was busier than first recorded
    after = projection(_series(counts), horizon=7)

    assert after is not before
    assert after.forecast.days[0].expected != before.forecast.days[0].expected
    assert projection_statistics()["misses"] == 2


def test_a_different_horizon_or_method_is_not_the_same_answer():
    from app.services.forecast import Method, forget_projections, projection

    forget_projections()
    series = _series([12, 9, 14, 11, 13, 5, 4] * 12)
    week = projection(series, horizon=7)
    fortnight = projection(series, horizon=14)
    naive = projection(series, horizon=7, method=Method.SEASONAL_NAIVE)

    assert len(week.forecast.days) == 7
    assert len(fortnight.forecast.days) == 14
    assert naive.forecast.method is Method.SEASONAL_NAIVE
    assert week.forecast.method is Method.POISSON


def test_a_history_too_short_to_forecast_still_raises_every_time():
    """An exception is not an answer to cache, and re-raising costs nothing: nothing was fitted."""
    from app.services.forecast import NotEnoughHistory, forget_projections, projection

    forget_projections()
    short = _series([3, 4, 5])
    for _ in range(3):
        with pytest.raises(NotEnoughHistory):
            projection(short, horizon=7)


def test_a_history_long_enough_to_fit_but_too_short_to_hold_any_back_has_no_accuracy():
    from app.services.forecast import LEAST_HISTORY, forget_projections, projection

    forget_projections()
    projected = projection(_series([10] * LEAST_HISTORY), horizon=7)
    assert projected.forecast.days
    assert projected.accuracy is None, "a method cannot report error it has not been measured on"

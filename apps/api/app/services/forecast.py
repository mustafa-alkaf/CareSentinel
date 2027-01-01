"""What the next fortnight looks like if nothing changes.

A forecast here is not a prediction that an outbreak is coming. It is the opposite: it is what an
*uneventful* continuation of this series looks like, with an interval around it. That makes it two
things at once — a staffing number, and a baseline an analyst can hold the next two weeks against.

Two methods, both explainable on one line, because a clinic's analyst has to be able to say where a
number came from:

* **Seasonal naive** — each weekday forecast as the mean of that weekday in recent weeks. No
  fitting, nothing to go wrong, and a strong baseline at short horizons.
* **Poisson regression** — counts on weekday and a linear trend, fitted by `PoissonRegressor`.
  Poisson because these are counts; the log link keeps the forecast positive and makes the trend
  multiplicative, which is how attendance actually grows.

The interval is the Poisson predictive interval at the fitted mean. It does **not** include
parameter uncertainty, so it is narrower than a fully Bayesian one: stated here rather than
implied, and the backtest below reports the coverage it actually achieves instead of the coverage
it claims.
"""

import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from functools import lru_cache
from statistics import fmean
from typing import Any

import numpy as np
from scipy.optimize import OptimizeWarning  # type: ignore[import-untyped]
from scipy.stats import poisson  # type: ignore[import-untyped]
from sklearn.linear_model import PoissonRegressor  # type: ignore[import-untyped]

from app.services.detection import Observation

#: The widest horizon worth offering. Past a fortnight a weekday baseline is guessing about a
#: different month, and says nothing that the long-run mean does not.
MAX_HORIZON = 14

#: Days of history a fitted forecast needs before it is worth fitting at all: four weeks, so every
#: weekday has four observations behind it.
LEAST_HISTORY = 28

#: The central interval reported. 0.9 rather than 0.95 because a count series is lumpy and a 95%
#: Poisson interval on a mean of three is [0, 7], which tells an analyst nothing.
INTERVAL = 0.9


class Method(StrEnum):
    SEASONAL_NAIVE = "seasonal_naive"
    POISSON = "poisson"


@dataclass(frozen=True, slots=True)
class Predicted:
    """One forecast day."""

    on: date
    expected: float
    lower: int
    upper: int


@dataclass(frozen=True, slots=True)
class Forecast:
    method: Method
    interval: float
    #: Days of history it was fitted on.
    history: int
    days: tuple[Predicted, ...]

    @property
    def total(self) -> float:
        return sum(day.expected for day in self.days)

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.value,
            "interval": self.interval,
            "history": self.history,
            "days": [
                {
                    "on": day.on.isoformat(),
                    "expected": round(day.expected, 2),
                    "lower": day.lower,
                    "upper": day.upper,
                }
                for day in self.days
            ],
        }


class NotEnoughHistory(ValueError):
    """Fewer days than the method needs. Not an occasion to guess."""


def forecast(
    series: Sequence[Observation],
    *,
    horizon: int = 7,
    method: Method = Method.POISSON,
    interval: float = INTERVAL,
) -> Forecast:
    """Forecast the next `horizon` days from a dense daily series, oldest first."""
    if not 1 <= horizon <= MAX_HORIZON:
        raise ValueError(f"the horizon is 1 to {MAX_HORIZON} days")
    if len(series) < LEAST_HISTORY:
        raise NotEnoughHistory(f"{len(series)} days of history; {LEAST_HISTORY} are needed")

    means = _seasonal(series) if method is Method.SEASONAL_NAIVE else _poisson(series, horizon)
    last = series[-1].on
    return Forecast(
        method=method,
        interval=interval,
        history=len(series),
        days=tuple(
            Predicted(
                on=last + timedelta(days=step + 1),
                expected=mean,
                lower=int(poisson.ppf((1 - interval) / 2, max(mean, 1e-9))),
                upper=int(poisson.ppf(1 - (1 - interval) / 2, max(mean, 1e-9))),
            )
            for step, mean in enumerate(means[:horizon])
        ),
    )


@dataclass(frozen=True, slots=True)
class Backtest:
    """How a method did on days it had not seen, over a rolling origin."""

    method: Method
    horizon: int
    origins: int
    mean_absolute_error: float
    root_mean_square_error: float
    #: The share of actual counts that fell inside the interval. Compare it with `interval`: the
    #: gap between claimed and achieved is the honest measure of the interval.
    coverage: float
    claimed: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.value,
            "horizon": self.horizon,
            "origins": self.origins,
            "mean_absolute_error": round(self.mean_absolute_error, 3),
            "root_mean_square_error": round(self.root_mean_square_error, 3),
            "coverage": round(self.coverage, 3),
            "claimed_coverage": self.claimed,
        }


def backtest(
    series: Sequence[Observation],
    *,
    horizon: int = 7,
    method: Method = Method.POISSON,
    interval: float = INTERVAL,
    step: int = 7,
) -> Backtest:
    """Walk an origin forward through the series, forecasting only from what came before it.

    A forecast measured on days it was fitted on is not a forecast. The origin starts as early as
    the method's history allows and moves forward a week at a time.
    """
    errors: list[float] = []
    inside = 0
    counted = 0
    origins = 0
    at = LEAST_HISTORY
    while at + horizon <= len(series):
        made = forecast(series[:at], horizon=horizon, method=method, interval=interval)
        for day, actual in zip(made.days, series[at : at + horizon], strict=False):
            errors.append(abs(day.expected - actual.count))
            inside += day.lower <= actual.count <= day.upper
            counted += 1
        origins += 1
        at += step

    if not counted:
        raise NotEnoughHistory("not enough days to forecast a held-out window")
    return Backtest(
        method=method,
        horizon=horizon,
        origins=origins,
        mean_absolute_error=fmean(errors),
        root_mean_square_error=float(np.sqrt(np.mean(np.square(errors)))),
        coverage=inside / counted,
        claimed=interval,
    )


def _seasonal(series: Sequence[Observation], weeks: int = 4) -> list[float]:
    """Each of the next seven days as the mean of that weekday in recent weeks."""
    by_weekday: dict[int, list[int]] = {day: [] for day in range(7)}
    for observation in series[-7 * weeks :]:
        by_weekday[observation.on.weekday()].append(observation.count)
    overall = fmean(observation.count for observation in series[-7 * weeks :])
    last = series[-1].on
    return [fmean(by_weekday[(last + timedelta(days=step + 1)).weekday()] or [overall]) for step in range(MAX_HORIZON)]


def _poisson(series: Sequence[Observation], horizon: int) -> list[float]:
    """Counts on weekday and a linear trend, with a log link."""
    rows = np.array([_features(index, observation.on) for index, observation in enumerate(series)])
    counts = np.array([observation.count for observation in series])
    model = PoissonRegressor(alpha=1e-4, max_iter=500)
    with warnings.catch_warnings():
        # scikit-learn 1.5 passes a solver option newer SciPy does not know. Harmless, and not
        # something an analyst running a forecast should have to read.
        warnings.simplefilter("ignore", OptimizeWarning)
        model.fit(rows, counts)
    last = series[-1].on
    ahead = np.array([_features(len(series) + step, last + timedelta(days=step + 1)) for step in range(horizon)])
    return [float(value) for value in model.predict(ahead)]


def _features(index: int, day: date) -> list[float]:
    """Six weekday indicators (Sunday is the reference) and the day number, scaled.

    The trend is divided by a week so its coefficient is "per week", which is the unit anybody
    reading the model would want, and keeps the solver well conditioned.
    """
    weekday = [1.0 if day.weekday() == which else 0.0 for which in range(6)]
    return [*weekday, index / 7.0]


# --- Reusing a fit ------------------------------------------------------------------------
# E4 measured the forecast endpoint at 362 ms where every other endpoint was under 30 ms, and at
# nearly a second once several analysts asked at once. The cause is not the forecast: one fit
# takes about 1.5 ms. It is the backtest, which walks an origin forward through 180 days and
# fits the model again at every step — roughly twenty fits, redone for every request.
#
# The answer to "how wrong has this method been on this history" is a property of the history,
# not of the request that asked. So it is computed once and kept.


@dataclass(frozen=True, slots=True)
class Projection:
    """A forecast and how wrong the method that made it has been."""

    forecast: Forecast
    #: None when there is history enough to forecast but not enough to hold any of it back.
    accuracy: Backtest | None


def projection(
    series: Sequence[Observation],
    *,
    horizon: int = 7,
    method: Method = Method.POISSON,
    interval: float = INTERVAL,
) -> Projection:
    """`forecast` and `backtest` together, computed once per distinct history.

    The cache is keyed on **the series itself**, not on a syndrome and a date. That is what makes
    it impossible to serve a stale answer: a count corrected this afternoon changes the series,
    which changes the key, and nothing has to remember to clear anything. Keying on "the last 180
    days of influenza-like illness" would have been smaller and would have needed an invalidation
    rule, which is the kind of rule that is right until somebody backfills a day.
    """
    return _projection(tuple((item.on, item.count) for item in series), horizon, method, interval)


@lru_cache(maxsize=256)
def _projection(
    observations: tuple[tuple[date, int], ...],
    horizon: int,
    method: Method,
    interval: float,
) -> Projection:
    series = [Observation(on=on, count=count) for on, count in observations]
    # Raised rather than cached: an exception is not memoised by lru_cache, and re-raising on a
    # series too short to forecast costs nothing, because nothing was fitted.
    made = forecast(series, horizon=horizon, method=method, interval=interval)
    try:
        measured: Backtest | None = backtest(series, horizon=horizon, method=method, interval=interval)
    except NotEnoughHistory:
        measured = None
    return Projection(forecast=made, accuracy=measured)


def forget_projections() -> None:
    """Drop every cached projection. For tests, and for a process that wants its memory back."""
    _projection.cache_clear()


def projection_statistics() -> dict[str, int]:
    """Hits, misses and size, so a test can show the cache is doing what it claims."""
    info = _projection.cache_info()
    return {"hits": info.hits, "misses": info.misses, "size": info.currsize}

"""Synthetic daily counts, with an outbreak put into them on purpose.

Detection cannot be evaluated on a real clinic's data, because nobody knows which days were
outbreak days. The standard answer is a simulator: generate a baseline whose shape is known,
inject an outbreak whose start and size are known, and ask each detector what it found. Everything
here is seeded and deterministic, so a reported number can be reproduced exactly.

What the simulator is *not* is evidence about this clinic. It is a statement about the methods:
"given a series that behaves like this, C2 finds a step of this size in this many days". Where the
real series behaves differently, the numbers transfer no further than that.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

import numpy as np

from app.services.detection import Observation

#: Monday to Sunday, as multiples of the daily mean. A clinic is busy on Monday and quiet at the
#: weekend, which is the periodicity that dominates attendance and the one a baseline must survive.
CLINIC_WEEK: tuple[float, ...] = (1.45, 1.15, 1.0, 1.0, 1.1, 0.4, 0.3)

#: A flat week, for asking what a detector does when there is no pattern to survive.
FLAT_WEEK: tuple[float, ...] = (1.0,) * 7


class Shape(StrEnum):
    """How an outbreak's extra cases arrive. The three shapes behave very differently."""

    #: Up to full size on the first day and level until it ends. The easy one.
    STEP = "step"
    #: Building linearly to full size on the last day. The one a single-day test loses.
    RAMP = "ramp"
    #: A sharp rise and a long tail, which is what a point-source outbreak looks like.
    EPIDEMIC = "epidemic"


@dataclass(frozen=True, slots=True)
class Baseline:
    """The series an uneventful clinic produces."""

    #: Mean presentations a day, before the weekday pattern is applied.
    daily_mean: float = 12.0
    weekday: tuple[float, ...] = field(default_factory=lambda: CLINIC_WEEK)
    #: Slow growth or decline, as a fraction of the mean per day. A clinic that is getting busier
    #: is a baseline problem, not an outbreak, and a detector has to survive it.
    trend_per_day: float = 0.0

    def expected(self, day: int, weekday: int) -> float:
        factor = self.weekday[weekday % len(self.weekday)]
        return max(0.0, self.daily_mean * factor * (1.0 + self.trend_per_day * day))


@dataclass(frozen=True, slots=True)
class Outbreak:
    """Extra cases, on top of the baseline, over a known span of days."""

    #: Index of the first outbreak day in the series.
    starting_day: int
    days: int = 10
    shape: Shape = Shape.RAMP
    #: Size at its peak, as a multiple of the baseline's daily mean. 1.0 doubles a normal day.
    magnitude: float = 1.0

    @property
    def last_day(self) -> int:
        return self.starting_day + self.days - 1

    def extra(self, day: int, daily_mean: float) -> float:
        """The expected number of extra cases on one day of the series."""
        if not self.starting_day <= day <= self.last_day:
            return 0.0
        through = (day - self.starting_day) / max(1, self.days - 1) if self.days > 1 else 1.0
        if self.shape is Shape.STEP:
            weight = 1.0
        elif self.shape is Shape.RAMP:
            weight = through
        else:
            # A sharp rise to a quarter of the way through, then a long decay: the shape of a
            # point-source outbreak, normalised so its peak is the stated magnitude.
            peak = 0.25
            weight = through / peak if through <= peak else max(0.0, 1.0 - (through - peak) / (1.0 - peak)) ** 0.7
        return daily_mean * self.magnitude * weight


@dataclass(frozen=True, slots=True)
class Simulated:
    """One generated series, and the answer key that goes with it."""

    counts: tuple[int, ...]
    #: What the generator expected each day, outbreak included. Not what a detector may use.
    expected: tuple[float, ...]
    #: The days the outbreak was actually present. Empty for a series with no outbreak in it.
    outbreak_days: frozenset[int]
    seed: int

    @property
    def days(self) -> int:
        return len(self.counts)

    def is_outbreak(self, day: int) -> bool:
        return day in self.outbreak_days


def simulate(
    *,
    days: int = 120,
    baseline: Baseline | None = None,
    outbreak: Outbreak | None = None,
    seed: int = 0,
    first_weekday: int = 0,
) -> Simulated:
    """Generate a series. Poisson counts around a weekday-shaped mean, plus any outbreak.

    Poisson because presentations are counts of independent arrivals, which is the assumption
    every one of these detectors is built on. A real clinic is over-dispersed relative to Poisson,
    which makes these false-alarm rates optimistic — stated here rather than discovered later.
    """
    if days < 1:
        raise ValueError("a series needs at least one day")
    if outbreak is not None and not 0 <= outbreak.starting_day <= days - 1:
        raise ValueError("the outbreak starts outside the series")
    baseline = baseline or Baseline()
    generator = np.random.default_rng(seed)

    expected: list[float] = []
    counts: list[int] = []
    for day in range(days):
        mean = baseline.expected(day, first_weekday + day)
        if outbreak is not None:
            mean += outbreak.extra(day, baseline.daily_mean)
        expected.append(mean)
        counts.append(int(generator.poisson(mean)))

    marked = (
        frozenset(range(outbreak.starting_day, min(outbreak.last_day, days - 1) + 1))
        if outbreak is not None
        else frozenset()
    )
    return Simulated(counts=tuple(counts), expected=tuple(expected), outbreak_days=marked, seed=seed)


def series_of(simulated: Simulated, *, starting: date) -> list[Observation]:
    """The generated counts as the detectors take them: one `Observation` a day, oldest first."""
    return [Observation(on=starting + timedelta(days=day), count=count) for day, count in enumerate(simulated.counts)]


def published_counts(counts: Sequence[int], *, minimum_count: int) -> tuple[int, ...]:
    """What is left of a series after suppression, read the way a naive consumer reads it.

    A withheld count comes back as `null`; anybody charting it, or feeding it to a detector, has to
    decide what a blank means, and the usual decision is zero. That is exactly the loss E3
    measures, so it is modelled here rather than wished away.
    """
    return tuple(0 if 0 < count < minimum_count else count for count in counts)

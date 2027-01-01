"""Deciding that a count is higher than it should be.

Five detectors, all of them reading a series of true counts (ADR 0020) and none of them reading
anything about a person. Four are published methods reimplemented here rather than taken from a
library, so that the exact variant is visible and can be cited:

* **C1, C2, C3** — the CDC's Early Aberration Reporting System, after Hutwagner et al., *Emerging
  Infectious Diseases* 9(3), 2003. C1 standardises today against the previous seven days; C2 does
  the same with a two-day gap, so that the start of an outbreak is not part of its own baseline;
  C3 accumulates three days of C2.
* **CUSUM** — a one-sided cumulative sum on the C2 standardisation, which notices a small rise
  held for a week that no single-day test will.
* **Day of week** — today against the same weekday in recent weeks. Not a seasonal baseline: a
  Farrington-style one needs years of history that a new clinic does not have, and pretending
  otherwise would be the kind of number this project exists to avoid.

Every detector returns a score for *every* day, alarm or not, with the baseline it used and the
count it would have taken to alarm. A detector that only reported its alarms could not be
evaluated, and a chart could not show how close a quiet week came.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from statistics import fmean, stdev

#: Below this, a standard deviation is treated as this instead. A baseline that never moved gives
#: a standard deviation of zero, against which any rise at all is infinitely many deviations: the
#: floor is what stops a flat series of zeros alarming on its first single case. It is a choice,
#: not a result, and it is the parameter to quarrel with first.
SIGMA_FLOOR = 1.0


class Detector(StrEnum):
    """Which method raised a signal. Stored with it: a signal without its method is an opinion."""

    C1 = "c1"
    C2 = "c2"
    C3 = "c3"
    CUSUM = "cusum"
    DAY_OF_WEEK = "day_of_week"


@dataclass(frozen=True, slots=True)
class Observation:
    """One day of the true series."""

    on: date
    count: int


@dataclass(frozen=True, slots=True)
class Score:
    """What a detector made of one day.

    `expected` and `threshold` are in counts, so they can be drawn on the same axis as the series;
    `statistic` is the method's own number, in its own units.
    """

    on: date
    count: int
    detector: Detector
    alarm: bool
    statistic: float | None
    expected: float | None
    threshold: float | None
    #: How many baseline days were available. Fewer than the method needs means no score at all.
    basis: int

    @property
    def scored(self) -> bool:
        return self.statistic is not None


@dataclass(frozen=True, slots=True)
class Ears:
    """C1, C2 and C3. One class because C3 is defined in terms of C2's statistic."""

    baseline_days: int = 7
    #: Days between the baseline and the day being tested. C1 uses none, C2 uses two, so that a
    #: rise that began the day before yesterday is not quietly included in what is expected.
    lag: int = 0
    #: Deviations above the baseline mean that count as an alarm.
    deviations: float = 3.0

    def describe(self) -> str:
        return f"baseline={self.baseline_days},lag={self.lag},deviations={self.deviations}"


@dataclass(frozen=True, slots=True)
class Cusum:
    """A one-sided upper cumulative sum, reset after it alarms."""

    #: The rise, in standard deviations, the chart is tuned to notice quickly. The usual 0.5 is
    #: half a deviation: smaller finds less, larger is slower.
    slack: float = 0.5
    #: How far the sum may run before it alarms. Higher means fewer false alarms and later ones.
    limit: float = 5.0
    standardise: Ears = field(default_factory=lambda: Ears(lag=2))

    def describe(self) -> str:
        return f"slack={self.slack},limit={self.limit},{self.standardise.describe()}"


@dataclass(frozen=True, slots=True)
class DayOfWeek:
    """Today against the same weekday in recent weeks, which is what a clinic's week looks like."""

    weeks: int = 5
    least_weeks: int = 3
    deviations: float = 3.0

    def describe(self) -> str:
        return f"weeks={self.weeks},least={self.least_weeks},deviations={self.deviations}"


#: C3 adds up three days of C2, counting only what each day had above one deviation, and alarms
#: above two. Hutwagner's "ultra-sensitive" setting, and the one that finds a slow start.
C3_FLOOR = 1.0
C3_LIMIT = 2.0


def ears(
    series: Sequence[Observation],
    *,
    detector: Detector = Detector.C2,
    settings: Ears | None = None,
) -> tuple[Score, ...]:
    """C1, C2 or C3 over a series, in order, with a score for every day."""
    if detector not in (Detector.C1, Detector.C2, Detector.C3):
        raise ValueError(f"{detector} is not an EARS detector")
    settings = settings or Ears(lag=0 if detector is Detector.C1 else 2)

    standardised = [_standardise(series, index, settings) for index in range(len(series))]
    if detector is Detector.C3:
        return tuple(_c3(series, standardised, index, settings) for index in range(len(series)))
    return tuple(
        _score(series[index], detector, found, settings, _available(series, index, settings))
        for index, found in enumerate(standardised)
    )


def cusum(series: Sequence[Observation], *, settings: Cusum | None = None) -> tuple[Score, ...]:
    """A one-sided CUSUM on the standardised series. The sum resets the day after it alarms."""
    settings = settings or Cusum()
    scores: list[Score] = []
    running = 0.0
    for index, observation in enumerate(series):
        found = _standardise(series, index, settings.standardise)
        if found is None:
            scores.append(_unscored(observation, Detector.CUSUM, _available(series, index, settings.standardise)))
            continue
        mean, sigma, statistic = found
        before = running
        running = max(0.0, running + statistic - settings.slack)
        alarm = running > settings.limit
        scores.append(
            Score(
                on=observation.on,
                count=observation.count,
                detector=Detector.CUSUM,
                alarm=alarm,
                statistic=running,
                expected=mean,
                # The count that would have pushed the sum over the limit today, given where it
                # already stood: a chart can draw it, and it moves as the sum fills up.
                threshold=mean + (settings.limit + settings.slack - before) * sigma,
                basis=settings.standardise.baseline_days,
            )
        )
        if alarm:
            running = 0.0
    return tuple(scores)


def day_of_week(series: Sequence[Observation], *, settings: DayOfWeek | None = None) -> tuple[Score, ...]:
    """Today against the same weekday in the weeks before it."""
    settings = settings or DayOfWeek()
    by_day = {observation.on: observation.count for observation in series}
    scores: list[Score] = []
    for observation in series:
        baseline = [
            by_day[observation.on - timedelta(days=7 * week)]
            for week in range(1, settings.weeks + 1)
            if observation.on - timedelta(days=7 * week) in by_day
        ]
        if len(baseline) < settings.least_weeks:
            scores.append(_unscored(observation, Detector.DAY_OF_WEEK, len(baseline)))
            continue
        mean = fmean(baseline)
        sigma = max(stdev(baseline) if len(baseline) > 1 else 0.0, SIGMA_FLOOR)
        statistic = (observation.count - mean) / sigma
        scores.append(
            Score(
                on=observation.on,
                count=observation.count,
                detector=Detector.DAY_OF_WEEK,
                alarm=statistic > settings.deviations,
                statistic=statistic,
                expected=mean,
                threshold=mean + settings.deviations * sigma,
                basis=len(baseline),
            )
        )
    return tuple(scores)


def run_all(series: Sequence[Observation]) -> dict[Detector, tuple[Score, ...]]:
    """Every detector over the same series. They disagree, and the disagreement is the finding."""
    return {
        Detector.C1: ears(series, detector=Detector.C1),
        Detector.C2: ears(series, detector=Detector.C2),
        Detector.C3: ears(series, detector=Detector.C3),
        Detector.CUSUM: cusum(series),
        Detector.DAY_OF_WEEK: day_of_week(series),
    }


def describe(detector: Detector) -> str:
    """The parameters a detector ran with, recorded beside every signal it raises."""
    if detector is Detector.C1:
        return Ears(lag=0).describe()
    if detector in (Detector.C2, Detector.C3):
        return Ears(lag=2).describe()
    if detector is Detector.CUSUM:
        return Cusum().describe()
    return DayOfWeek().describe()


def _standardise(series: Sequence[Observation], index: int, settings: Ears) -> tuple[float, float, float] | None:
    """The baseline mean, the standard deviation used, and today in deviations above the mean."""
    last = index - settings.lag
    first = last - settings.baseline_days
    if first < 0:
        return None
    baseline = [observation.count for observation in series[first:last]]
    if len(baseline) < settings.baseline_days:
        return None
    mean = fmean(baseline)
    sigma = max(stdev(baseline) if len(baseline) > 1 else 0.0, SIGMA_FLOOR)
    return mean, sigma, (series[index].count - mean) / sigma


def _available(series: Sequence[Observation], index: int, settings: Ears) -> int:
    return max(0, min(index - settings.lag, settings.baseline_days))


def _score(
    observation: Observation,
    detector: Detector,
    found: tuple[float, float, float] | None,
    settings: Ears,
    available: int,
) -> Score:
    if found is None:
        return _unscored(observation, detector, available)
    mean, sigma, statistic = found
    return Score(
        on=observation.on,
        count=observation.count,
        detector=detector,
        alarm=statistic > settings.deviations,
        statistic=statistic,
        expected=mean,
        threshold=mean + settings.deviations * sigma,
        basis=settings.baseline_days,
    )


def _unscored(observation: Observation, detector: Detector, basis: int) -> Score:
    """A day the method cannot speak about yet. Not an absence of an outbreak."""
    return Score(
        on=observation.on,
        count=observation.count,
        detector=detector,
        alarm=False,
        statistic=None,
        expected=None,
        threshold=None,
        basis=basis,
    )


def _c3(
    series: Sequence[Observation],
    standardised: Sequence[tuple[float, float, float] | None],
    index: int,
    settings: Ears,
) -> Score:
    """Three days of C2, counting only what each had above one deviation."""
    today = standardised[index]
    if today is None or index < 2 or standardised[index - 1] is None or standardised[index - 2] is None:
        return _unscored(series[index], Detector.C3, _available(series, index, settings))
    carried = sum(
        max(0.0, found[2] - C3_FLOOR) for found in (standardised[index - 1], standardised[index - 2]) if found
    )
    mean, sigma, statistic = today
    total = carried + max(0.0, statistic - C3_FLOOR)
    return Score(
        on=series[index].on,
        count=series[index].count,
        detector=Detector.C3,
        alarm=total > C3_LIMIT,
        statistic=total,
        expected=mean,
        # What today would have had to be for the three days together to cross the limit.
        threshold=mean + (C3_FLOOR + max(0.0, C3_LIMIT - carried)) * sigma,
        basis=settings.baseline_days,
    )

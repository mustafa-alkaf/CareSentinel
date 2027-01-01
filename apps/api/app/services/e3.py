"""E3: what each detector finds, how late it finds it, how often it cries wolf, and what
suppression costs.

Four measures, over simulated series whose answer key is known:

* **detection rate** — the share of outbreaks where at least one alarm fell on an outbreak day.
* **time to detection** — for those, the days from the outbreak's first day to that alarm. A method
  that finds everything a fortnight late has found nothing worth acting on.
* **false alarms per month** — alarms per 30 days on series with no outbreak in them at all. Kept
  separate from the outbreak runs on purpose: a false-alarm rate measured on days next to a real
  outbreak is measuring the detector's tail, not its specificity.
* **the cost of suppression** — every measure again, on the published series, where a withheld
  count reads as zero (ADR 0020). Detection inside the clinic runs on the true counts; this arm is
  what an outside analyst, given only what may be published, would be able to find.

Detection is causal: a day's score depends only on that day and the ones before it, so running a
detector once over a whole series gives exactly what running it afresh each day would have given.
A test pins that, because the whole experiment rests on it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from statistics import fmean, median
from typing import Any

from app.services.detection import Detector, Score, run_all
from app.services.simulation import (
    Baseline,
    Outbreak,
    Shape,
    Simulated,
    published_counts,
    series_of,
    simulate,
)

#: Day zero of every simulated series. Arbitrary, and a Monday, so the weekday pattern lines up.
EPOCH = date(2026, 1, 5)

#: A syndrome the clinic sees a few of a day, where a quiet weekend falls under the publishable
#: minimum and the published series stops agreeing with the true one.
RARE = Baseline(daily_mean=3.0)

#: The arm names, which are the experiment's question.
TRUE_COUNTS = "true counts"
PUBLISHED_COUNTS = "published counts"


@dataclass(frozen=True, slots=True)
class Scenario:
    """One thing to be found — or, with no outbreak, one chance to cry wolf."""

    name: str
    outbreak: Outbreak | None
    baseline: Baseline = field(default_factory=Baseline)
    days: int = 180

    @property
    def describes(self) -> str:
        if self.outbreak is None:
            return "no outbreak"
        return (
            f"{self.outbreak.shape.value}, {self.outbreak.days} days, peak {self.outbreak.magnitude:g}× the daily mean"
        )


@dataclass(frozen=True, slots=True)
class Found:
    """What one detector did with one simulated series."""

    detector: Detector
    detected: bool
    #: Days from the outbreak's first day to the first alarm inside it. None when not detected.
    days_late: int | None
    #: Alarms on days with no outbreak on them.
    false_alarms: int
    #: Days the detector could score at all, which is what a false-alarm rate is a rate of.
    scored_days: int


@dataclass(frozen=True, slots=True)
class Measured:
    """One detector, one arm, one scenario, over every run of it."""

    detector: Detector
    runs: int
    detected: int
    days_late: tuple[int, ...]
    false_alarms: int
    scored_days: int
    #: False when the scenario had nothing to find, where a detection rate would be a category
    #: error rather than a zero.
    had_an_outbreak: bool = True

    @property
    def detection_rate(self) -> float | None:
        if not self.had_an_outbreak or not self.runs:
            return None
        return self.detected / self.runs

    @property
    def mean_days_late(self) -> float | None:
        return fmean(self.days_late) if self.days_late else None

    @property
    def median_days_late(self) -> float | None:
        return median(self.days_late) if self.days_late else None

    @property
    def false_alarms_per_month(self) -> float | None:
        return 30 * self.false_alarms / self.scored_days if self.scored_days else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "detector": self.detector.value,
            "runs": self.runs,
            "detected": self.detected,
            "detection_rate": _rounded(self.detection_rate),
            "mean_days_late": _rounded(self.mean_days_late),
            "median_days_late": _rounded(self.median_days_late),
            "false_alarms": self.false_alarms,
            "scored_days": self.scored_days,
            "false_alarms_per_month": _rounded(self.false_alarms_per_month),
        }


@dataclass(frozen=True, slots=True)
class Result:
    """One scenario, one arm."""

    scenario: str
    describes: str
    arm: str
    measured: tuple[Measured, ...]

    def of(self, detector: Detector) -> Measured:
        return next(item for item in self.measured if item.detector is detector)

    def as_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "describes": self.describes,
            "arm": self.arm,
            "detectors": [item.as_dict() for item in self.measured],
        }


@dataclass(frozen=True, slots=True)
class Report:
    runs: int
    minimum_count: int
    results: tuple[Result, ...]

    def of(self, scenario: str, arm: str) -> Result:
        return next(item for item in self.results if item.scenario == scenario and item.arm == arm)

    def as_dict(self) -> dict[str, Any]:
        return {
            "experiment": "E3: syndromic detection on simulated outbreaks",
            "runs_per_scenario": self.runs,
            "minimum_count": self.minimum_count,
            "arms": [TRUE_COUNTS, PUBLISHED_COUNTS],
            "notice": (
                "Simulated series with Poisson noise. A real clinic is over-dispersed relative to "
                "Poisson, which makes these false-alarm rates optimistic."
            ),
            "results": [result.as_dict() for result in self.results],
        }

    def table(self) -> str:
        """The report as an analyst would read it: a row per detector, a block per scenario."""
        lines: list[str] = []
        for scenario in dict.fromkeys(result.scenario for result in self.results):
            lines.append(f"\n{scenario}")
            header = f"  {'detector':<13} {'arm':<17} {'found':>7} {'days late':>10} {'false/month':>12}"
            lines.append(header)
            lines.append("  " + "-" * (len(header) - 2))
            for arm in (TRUE_COUNTS, PUBLISHED_COUNTS):
                for item in self.of(scenario, arm).measured:
                    rate = "—" if item.detection_rate is None else f"{item.detection_rate:6.1%}"
                    late = "—" if item.mean_days_late is None else f"{item.mean_days_late:10.1f}"
                    false = "—" if item.false_alarms_per_month is None else f"{item.false_alarms_per_month:12.2f}"
                    lines.append(f"  {item.detector.value:<13} {arm:<17} {rate:>7} {late:>10} {false:>12}")
        return "\n".join(lines)


def scenarios() -> tuple[Scenario, ...]:
    """The scenarios E3 reports. Three shapes at two sizes, plus a series with nothing in it.

    The outbreak starts well after the longest lead-in any detector needs, so that every method is
    given its full baseline and the comparison is between methods rather than between warm-ups.
    """
    start = 120
    return (
        Scenario(name="control", outbreak=None),
        Scenario(name="step, small", outbreak=Outbreak(starting_day=start, days=10, shape=Shape.STEP, magnitude=0.5)),
        Scenario(name="step, large", outbreak=Outbreak(starting_day=start, days=10, shape=Shape.STEP, magnitude=1.5)),
        Scenario(name="ramp, small", outbreak=Outbreak(starting_day=start, days=14, shape=Shape.RAMP, magnitude=0.5)),
        Scenario(name="ramp, large", outbreak=Outbreak(starting_day=start, days=14, shape=Shape.RAMP, magnitude=1.5)),
        Scenario(
            name="epidemic curve",
            outbreak=Outbreak(starting_day=start, days=21, shape=Shape.EPIDEMIC, magnitude=1.5),
        ),
        # A rare syndrome, where suppression actually bites: a clinic seeing three of these a day
        # is below the publishable minimum every weekend, so the published series has holes in it
        # that the true one does not. This is the pair of scenarios the suppression question is
        # really asked in — on a common syndrome the threshold is never reached.
        Scenario(name="rare syndrome, control", outbreak=None, baseline=RARE),
        Scenario(
            name="rare syndrome, step",
            outbreak=Outbreak(starting_day=start, days=10, shape=Shape.STEP, magnitude=1.5),
            baseline=RARE,
        ),
    )


def run(*, runs: int = 200, minimum_count: int = 5, chosen: Sequence[Scenario] | None = None) -> Report:
    """Run every scenario on both arms. Seeded, so the same call gives the same report."""
    results: list[Result] = []
    for index, scenario in enumerate(chosen or scenarios()):
        for arm in (TRUE_COUNTS, PUBLISHED_COUNTS):
            found: dict[Detector, list[Found]] = {detector: [] for detector in Detector}
            for attempt in range(runs):
                seed = 1_000 * (index + 1) + attempt
                simulated = simulate(
                    days=scenario.days, baseline=scenario.baseline, outbreak=scenario.outbreak, seed=seed
                )
                counts = (
                    simulated.counts
                    if arm == TRUE_COUNTS
                    else published_counts(simulated.counts, minimum_count=minimum_count)
                )
                shown = as_published(simulated, counts)
                for detector, scores in run_all(series_of(shown, starting=EPOCH)).items():
                    found[detector].append(_found(detector, scores, shown.outbreak_days))
            results.append(
                Result(
                    scenario=scenario.name,
                    describes=scenario.describes,
                    arm=arm,
                    measured=tuple(
                        _measured(detector, runs, attempts, had_an_outbreak=scenario.outbreak is not None)
                        for detector, attempts in found.items()
                    ),
                )
            )
    return Report(runs=runs, minimum_count=minimum_count, results=tuple(results))


def as_published(simulated: Simulated, counts: tuple[int, ...]) -> Simulated:
    """The same run with its counts replaced, keeping the answer key it is scored against."""
    return replace(simulated, counts=counts)


def _found(detector: Detector, scores: Sequence[Score], outbreak_days: frozenset[int]) -> Found:
    detected = False
    days_late: int | None = None
    false_alarms = 0
    scored_days = 0
    first_outbreak_day = min(outbreak_days) if outbreak_days else None
    for day, score in enumerate(scores):
        if not score.scored:
            continue
        scored_days += 1
        if not score.alarm:
            continue
        if day in outbreak_days:
            if not detected:
                detected = True
                assert first_outbreak_day is not None
                days_late = day - first_outbreak_day
        else:
            false_alarms += 1
    return Found(
        detector=detector,
        detected=detected,
        days_late=days_late,
        false_alarms=false_alarms,
        scored_days=scored_days,
    )


def _measured(detector: Detector, runs: int, attempts: Sequence[Found], *, had_an_outbreak: bool) -> Measured:
    return Measured(
        detector=detector,
        had_an_outbreak=had_an_outbreak,
        runs=runs,
        detected=sum(1 for attempt in attempts if attempt.detected),
        days_late=tuple(attempt.days_late for attempt in attempts if attempt.days_late is not None),
        false_alarms=sum(attempt.false_alarms for attempt in attempts),
        scored_days=sum(attempt.scored_days for attempt in attempts),
    )


def _rounded(value: float | None, places: int = 4) -> float | None:
    return None if value is None else round(value, places)

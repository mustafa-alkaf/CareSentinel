"""E5: scoring a usability study, including the parts that are easy to score wrongly.

The arithmetic here is small and almost all of it is a trap.

**The SUS is not a percentage.** A score of 68 is not "68% usable" and not a D grade. The scale is
0–100 by construction, the published *mean* across hundreds of studies is about 68, and a score is
read against that distribution rather than against 100. The percentile conversion is strongly
non-linear — 68 is the 50th percentile, 80 is about the 90th — so reporting a raw score next to a
school-style grade invites exactly the reading the instrument does not support.

**A small sample is not a precise one.** With five to ten participants the interval around a mean
SUS or a completion rate is wide enough to contain most conclusions anybody would want to draw.
Every figure here is therefore reported with an interval, and the interval for a proportion is the
adjusted-Wald one (Agresti–Coull), because the textbook normal interval is badly wrong at these
sizes: four successes out of four gives the impossible 100% ± 0%.

**The facilitator's judgement is in the numbers.** Task success is recorded as observed against a
stated criterion, but whether a participant "understood" the withheld count is a person's reading
of what another person said. That is a limitation to write down, not a bias to correct away with
arithmetic.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from scipy.stats import t as student_t  # type: ignore[import-untyped]

#: The published mean of the System Usability Scale across a large body of studies (Sauro & Lewis),
#: and the only reason to use a 1996 questionnaire rather than better questions: it is comparable.
SUS_PUBLISHED_MEAN = 68.0

#: SUS items, in order, are alternately positively and negatively worded. Scoring the negative ones
#: as if they were positive is the classic error and silently flatters the result.
SUS_ITEMS = 10
SUS_POINTS = 5

#: Sauro & Lewis's curved grading of a SUS score, with the lower bound of each grade.
SUS_GRADES: tuple[tuple[float, str], ...] = (
    (84.1, "A"),
    (80.8, "B+"),
    (78.9, "B"),
    (77.2, "B-"),
    (74.1, "C+"),
    (72.6, "C"),
    (71.1, "C-"),
    (65.0, "D"),
    (0.0, "F"),
)


class InvalidResponse(ValueError):
    """A response that cannot be scored, rather than one that scores badly."""


def sus_score(answers: Sequence[int]) -> float:
    """Score one participant's SUS answers, each 1–5 in the published item order.

    Odd items are positively worded and contribute `answer - 1`; even items are negatively worded
    and contribute `5 - answer`. The sum, 0–40, is multiplied by 2.5 to reach 0–100.
    """
    if len(answers) != SUS_ITEMS:
        raise InvalidResponse(f"The SUS has {SUS_ITEMS} items; got {len(answers)}")
    if any(not isinstance(answer, int) or not 1 <= answer <= SUS_POINTS for answer in answers):
        raise InvalidResponse(f"Every SUS answer must be an integer 1–{SUS_POINTS}; got {list(answers)}")
    positive = sum(answer - 1 for answer in answers[0::2])
    negative = sum(SUS_POINTS - answer for answer in answers[1::2])
    return (positive + negative) * 2.5


def sus_grade(score: float) -> str:
    """The curved grade for a SUS score. Reported *with* the score, never instead of it."""
    for lower, grade in SUS_GRADES:
        if score >= lower:
            return grade
    return "F"


@dataclass(frozen=True)
class Interval:
    """An estimate and the range the evidence actually supports."""

    estimate: float
    low: float
    high: float

    def rounded(self, places: int = 1) -> dict[str, float]:
        return {
            "estimate": round(self.estimate, places),
            "low": round(self.low, places),
            "high": round(self.high, places),
        }


#: 95% two-sided. Hard-coded rather than configurable: a study that chooses its confidence level
#: after seeing the data is not reporting a confidence level.
Z = 1.959964


def mean_interval(values: Sequence[float]) -> Interval:
    """Mean with a 95% t-interval. One observation has a mean and no interval, and says so."""
    if not values:
        raise InvalidResponse("No values to average")
    mean = statistics.fmean(values)
    if len(values) < 2:
        return Interval(mean, float("nan"), float("nan"))
    # The t multiplier, not 1.96. At five participants it is 2.78, and using the normal multiplier
    # instead would report an interval 40% narrower than the evidence supports — which is the whole
    # mistake this function exists to avoid.
    multiplier = float(student_t.ppf(0.975, len(values) - 1))
    margin = multiplier * statistics.stdev(values) / math.sqrt(len(values))
    return Interval(mean, mean - margin, mean + margin)


def proportion_interval(successes: int, trials: int) -> Interval:
    """Adjusted-Wald (Agresti–Coull) interval for a proportion, which small samples need.

    The textbook interval gives 100% ± 0% for four out of four, which claims certainty from four
    observations. This adds two notional successes and two notional failures before computing the
    interval, which is the standard recommendation for usability-sized samples.
    """
    if trials <= 0:
        raise InvalidResponse("A proportion of no trials is not a number")
    if not 0 <= successes <= trials:
        raise InvalidResponse(f"{successes} successes out of {trials} trials is not possible")
    estimate = successes / trials
    adjusted_trials = trials + Z**2
    adjusted_estimate = (successes + Z**2 / 2) / adjusted_trials
    margin = Z * math.sqrt(adjusted_estimate * (1 - adjusted_estimate) / adjusted_trials)
    return Interval(
        estimate * 100, max(0.0, (adjusted_estimate - margin)) * 100, min(1.0, adjusted_estimate + margin) * 100
    )


#: Task outcomes, in the order they are reported. "Assisted" is kept apart from both: a participant
#: who got there after a hint did not fail, and counting it as a success hides the hint.
OUTCOMES = ("success", "assisted", "failure")


@dataclass(frozen=True)
class TaskResult:
    """What happened when the participants attempted one task."""

    task_id: str
    attempts: int
    successes: int
    assisted: int
    failures: int
    completion: Interval
    seconds: Interval | None
    ease: Interval | None

    def as_report(self) -> dict[str, Any]:
        return {
            "task": self.task_id,
            "attempts": self.attempts,
            "success": self.successes,
            "assisted": self.assisted,
            "failure": self.failures,
            "completion_percent": self.completion.rounded(),
            "seconds": self.seconds.rounded() if self.seconds else None,
            "ease_1_to_7": self.ease.rounded(2) if self.ease else None,
        }


@dataclass(frozen=True)
class Participant:
    """One person's session. `identifier` is a code, never a name (see docs/e5-usability.md)."""

    identifier: str
    role: str
    sus: tuple[int, ...] | None
    tasks: tuple[dict[str, Any], ...]

    @property
    def sus_score(self) -> float | None:
        return sus_score(list(self.sus)) if self.sus else None


def read_participant(document: dict[str, Any]) -> Participant:
    """Validate one response file, refusing anything that would score into a wrong number."""
    for field in ("participant", "role", "tasks"):
        if field not in document:
            raise InvalidResponse(f"A response needs a {field!r} field")
    if not isinstance(document["tasks"], list) or not document["tasks"]:
        raise InvalidResponse("A response needs at least one task attempt")

    tasks: list[dict[str, Any]] = []
    for attempt in document["tasks"]:
        if "id" not in attempt or "outcome" not in attempt:
            raise InvalidResponse(f"A task attempt needs 'id' and 'outcome': {attempt!r}")
        if attempt["outcome"] not in OUTCOMES:
            raise InvalidResponse(f"Outcome must be one of {OUTCOMES}; got {attempt['outcome']!r}")
        if attempt.get("ease") is not None and not 1 <= attempt["ease"] <= 7:
            raise InvalidResponse(f"Ease is a 1–7 answer; got {attempt['ease']!r}")
        if attempt.get("seconds") is not None and attempt["seconds"] < 0:
            raise InvalidResponse("A task cannot take negative time")
        tasks.append(dict(attempt))

    answers = document.get("sus")
    if answers is not None:
        sus_score(answers)  # Validate now, so a bad questionnaire fails at read time.

    return Participant(
        identifier=str(document["participant"]),
        role=str(document["role"]),
        sus=tuple(answers) if answers else None,
        tasks=tuple(tasks),
    )


def score_task(task_id: str, attempts: Sequence[dict[str, Any]]) -> TaskResult:
    outcomes = [attempt["outcome"] for attempt in attempts]
    successes = outcomes.count("success")
    durations = [float(a["seconds"]) for a in attempts if a.get("seconds") is not None]
    eases = [float(a["ease"]) for a in attempts if a.get("ease") is not None]
    return TaskResult(
        task_id=task_id,
        attempts=len(attempts),
        successes=successes,
        assisted=outcomes.count("assisted"),
        failures=outcomes.count("failure"),
        completion=proportion_interval(successes, len(attempts)),
        seconds=mean_interval(durations) if durations else None,
        ease=mean_interval(eases) if eases else None,
    )


def score_study(participants: Iterable[Participant]) -> dict[str, Any]:
    """The whole study as one report, with every figure's uncertainty beside it."""
    people = list(participants)
    if not people:
        raise InvalidResponse("No participants to score")

    by_task: dict[str, list[dict[str, Any]]] = {}
    for person in people:
        for attempt in person.tasks:
            by_task.setdefault(str(attempt["id"]), []).append(attempt)

    scores = [score for score in (person.sus_score for person in people) if score is not None]
    overall_attempts = sum(len(attempts) for attempts in by_task.values())
    overall_successes = sum(
        1 for attempts in by_task.values() for attempt in attempts if attempt["outcome"] == "success"
    )

    report: dict[str, Any] = {
        "participants": len(people),
        "roles": sorted({person.role for person in people}),
        "task_attempts": overall_attempts,
        "completion_percent": proportion_interval(overall_successes, overall_attempts).rounded(),
        "tasks": [score_task(task_id, attempts).as_report() for task_id, attempts in sorted(by_task.items())],
        "sus": None,
    }
    if scores:
        interval = mean_interval(scores)
        report["sus"] = {
            "responses": len(scores),
            "mean": interval.rounded(),
            "grade": sus_grade(interval.estimate),
            "scores": sorted(round(score, 1) for score in scores),
            "published_mean": SUS_PUBLISHED_MEAN,
            "reading": (
                "A SUS score is read against a published mean of about 68, not against 100, and is "
                "not a percentage. With this many participants the interval is wide; the grade is "
                "reported because it is conventional, not because it is precise."
            ),
        }
    return report

"""Daily counts, and the suppression applied to them on the way out.

These are two jobs on purpose, and keeping them apart is the whole design (ADR 0020):

* :func:`series` reads the true counts. Detection, forecasting and every experiment run on these,
  because an algorithm fed blanks would be measuring the suppression rather than the outbreak.
* :func:`suppress` turns a series into what may leave the API. It is a pure function of a series
  and a threshold, so a reviewer can read the rule in one place, and E3 can run detection on both
  and report what the protection cost.

Nothing here can re-identify anybody by itself — the rows it reads hold a date, a band and a
district and nothing else (ADR 0019). Suppression protects against the *other* half of the
problem: a count of one, in one district, on one day, in a small place, is a person, whatever the
schema says.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.surveillance import ALL_PRESENTATIONS, EventSource, SurveillanceEvent
from app.services.syndromes import UNKNOWN

#: The key a point's own total is reported under, in a grouped series.
TOTAL = "total"

#: Why a number is not there. Shown to the analyst verbatim: a blank with no reason is a bug
#: report waiting to happen.
BELOW_MINIMUM = "fewer than the minimum publishable count"
PROTECTS_ANOTHER = "withheld so that another withheld count cannot be worked out"


class Interval(StrEnum):
    """How the days are bucketed. Detection runs on days; a week hides far less of itself."""

    DAY = "day"
    WEEK = "week"


class Dimension(StrEnum):
    """What a point may be broken down by. One at a time, never crossed.

    Crossing two dimensions multiplies the cells and divides the counts, which is how a table ends
    up being mostly suppressed and still leaking through its own margins.
    """

    DISTRICT = "district"
    AGE_BAND = "age_band"
    SEX = "sex"
    URGENCY = "urgency"


_COLUMN = {
    Dimension.DISTRICT: SurveillanceEvent.district,
    Dimension.AGE_BAND: SurveillanceEvent.age_band,
    Dimension.SEX: SurveillanceEvent.sex,
    Dimension.URGENCY: SurveillanceEvent.urgency,
}


@dataclass(frozen=True, slots=True)
class Point:
    """One bucket of the true series."""

    starting: date
    total: int
    by_group: Mapping[str, int]

    @property
    def groups(self) -> tuple[str, ...]:
        return tuple(self.by_group)


@dataclass(frozen=True, slots=True)
class Series:
    """True counts. Never returned from the API; see :func:`suppress`."""

    syndrome: str
    source: EventSource | None
    interval: Interval
    dimension: Dimension | None
    starting: date
    ending: date
    points: tuple[Point, ...]

    @property
    def total(self) -> int:
        return sum(point.total for point in self.points)


@dataclass(frozen=True, slots=True)
class Published:
    """A number, or the reason there is not one."""

    value: int | None
    withheld: str | None = None

    @classmethod
    def of(cls, value: int) -> "Published":
        return cls(value=value)

    @classmethod
    def hidden(cls, reason: str) -> "Published":
        return cls(value=None, withheld=reason)


@dataclass(frozen=True, slots=True)
class PublishedPoint:
    starting: date
    total: Published
    by_group: Mapping[str, Published]


@dataclass(frozen=True, slots=True)
class PublishedSeries:
    """What an analyst is given: the same shape, with the small numbers taken out."""

    syndrome: str
    source: EventSource | None
    interval: Interval
    dimension: Dimension | None
    starting: date
    ending: date
    minimum_count: int
    points: tuple[PublishedPoint, ...]
    #: How many numbers were withheld, so a chart can say so rather than look like a quiet week.
    withheld: int


def series(
    db: Session,
    *,
    syndrome: str = ALL_PRESENTATIONS,
    starting: date,
    ending: date,
    source: EventSource | None = None,
    interval: Interval = Interval.DAY,
    dimension: Dimension | None = None,
) -> Series:
    """The true counts for a syndrome over a span of dates, with no suppression applied.

    Every bucket in the span is present, including the empty ones: a day with nobody on it is a
    fact about that day, and a series with holes in it cannot be fed to a baseline.
    """
    if ending < starting:
        raise ValueError("the series ends before it starts")

    buckets = _buckets(starting, ending, interval)
    totals = dict.fromkeys(buckets, 0)
    grouped: dict[date, dict[str, int]] = {bucket: {} for bucket in buckets}
    values: list[str] = []

    for row in db.execute(_query(syndrome, starting, ending, source, dimension)):
        event_on, count = row[0], row[-1]
        bucket = _bucket_of(event_on, starting, interval)
        totals[bucket] += count
        if dimension is not None:
            name = row[1] or UNKNOWN
            grouped[bucket][name] = grouped[bucket].get(name, 0) + count
            if name not in values:
                values.append(name)

    order = sorted(values)
    points = tuple(
        Point(
            starting=bucket,
            total=totals[bucket],
            by_group={name: grouped[bucket].get(name, 0) for name in order} if dimension else {},
        )
        for bucket in buckets
    )
    return Series(
        syndrome=syndrome,
        source=source,
        interval=interval,
        dimension=dimension,
        starting=starting,
        ending=ending,
        points=points,
    )


def suppress(counted: Series, *, minimum_count: int) -> PublishedSeries:
    """Take the small numbers out of a series, and out of what the rest of it would give away.

    Three rules, applied to each bucket on its own:

    1. A count of zero is published. There is nobody in it to re-identify, and a reader who
       cannot tell "nobody came" from "we are not saying" cannot read the series at all.
    2. A count between one and the threshold is withheld.
    3. Where a bucket's total is published and exactly one of its groups was withheld, the
       withheld number is the total minus the rest — so the smallest published group goes too, or
       the total itself where there is no second group to hide behind.

    Rule 3 is the one that is usually missing. Without it the table is suppressed and the numbers
    are still there, one subtraction away.
    """
    points: list[PublishedPoint] = []
    withheld = 0
    for point in counted.points:
        total = _published(point.total, minimum_count)
        groups = {name: _published(value, minimum_count) for name, value in point.by_group.items()}
        if total.value is not None:
            total = _protect(total, groups, point.by_group)
        points.append(PublishedPoint(starting=point.starting, total=total, by_group=groups))
        withheld += (total.value is None) + sum(1 for cell in groups.values() if cell.value is None)

    return PublishedSeries(
        syndrome=counted.syndrome,
        source=counted.source,
        interval=counted.interval,
        dimension=counted.dimension,
        starting=counted.starting,
        ending=counted.ending,
        minimum_count=minimum_count,
        points=tuple(points),
        withheld=withheld,
    )


def _published(value: int, minimum_count: int) -> Published:
    if value == 0 or value >= minimum_count:
        return Published.of(value)
    return Published.hidden(BELOW_MINIMUM)


def _protect(total: Published, groups: dict[str, Published], true: Mapping[str, int]) -> Published:
    """Withhold a second cell where one alone would be the total minus the rest.

    Mutates `groups`, and returns the total — which is itself the cell to withhold if a bucket
    ever turns up with nothing else to hide behind. Two withheld groups are safe: their sum is
    known, neither of them is.
    """
    hidden = [name for name, cell in groups.items() if cell.value is None]
    if len(hidden) != 1:
        return total
    published = [name for name, cell in groups.items() if cell.value is not None]
    if not published:
        # Only reachable if a total ever stops being the sum of its groups. As long as it is, one
        # withheld group and no published ones means the total equals that group, so the total was
        # below the minimum and rule 1 has already withheld it.
        return Published.hidden(PROTECTS_ANOTHER)
    smallest = min(published, key=lambda name: (true[name], name))
    groups[smallest] = Published.hidden(PROTECTS_ANOTHER)
    return total


def _query(
    syndrome: str,
    starting: date,
    ending: date,
    source: EventSource | None,
    dimension: Dimension | None,
) -> Select[Any]:
    """One row per day and group value. Grouped in the database; bucketed and filled in Python,
    because date truncation is the one piece of SQL that PostgreSQL and SQLite do not share."""
    columns: list[Any] = [SurveillanceEvent.occurred_on]
    if dimension is not None:
        columns.append(_COLUMN[dimension])
    statement = (
        select(*columns, func.count())
        .where(
            SurveillanceEvent.syndrome == syndrome,
            SurveillanceEvent.occurred_on >= starting,
            SurveillanceEvent.occurred_on <= ending,
        )
        .group_by(*columns)
    )
    if source is not None:
        statement = statement.where(SurveillanceEvent.source == source)
    return statement


def _buckets(starting: date, ending: date, interval: Interval) -> Sequence[date]:
    """Every bucket start in the span, in order, empty ones included."""
    step = timedelta(days=7 if interval is Interval.WEEK else 1)
    first = _bucket_of(starting, starting, interval)
    out: list[date] = []
    current = first
    while current <= ending:
        out.append(current)
        current = current + step
    return out


def _bucket_of(day: date, anchor: date, interval: Interval) -> date:
    """The start of the bucket a day falls in.

    Weeks are counted from the first day asked for, not from Monday: the question is usually "the
    last eight weeks", and a leading part-week makes the first point look like a drop.
    """
    if interval is Interval.DAY:
        return day
    return anchor + timedelta(days=((day - anchor).days // 7) * 7)

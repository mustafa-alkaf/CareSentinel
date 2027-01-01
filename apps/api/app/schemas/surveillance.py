"""What surveillance looks like from outside the clinic.

Every count here has already been through suppression, so a number is an `int` or it is `null`
with a reason beside it. The reason is part of the contract rather than a nicety: a chart that
cannot tell "nobody came" from "we are not saying" will draw the second as the first.
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.surveillance import EventSource
from app.services.counts import Dimension, Interval, PublishedSeries


class PublishedCount(BaseModel):
    """A count, or the reason there is not one."""

    value: int | None = Field(None, description="The count; null when withheld")
    withheld: str | None = Field(None, description="Why the count is not given")


class CountPoint(BaseModel):
    starting: date = Field(description="The first day of the bucket")
    total: PublishedCount
    by_group: dict[str, PublishedCount] = Field(
        default_factory=dict, description="Empty unless a dimension was asked for"
    )


class CountSeries(BaseModel):
    """A syndrome over time, as it may be published."""

    syndrome: str
    source: EventSource | None = Field(None, description="null means triage and visits together")
    interval: Interval
    dimension: Dimension | None = None
    starting: date
    ending: date
    minimum_count: int = Field(description="Counts below this, other than zero, are withheld")
    withheld: int = Field(description="How many counts in this series were withheld")
    definitions_version: str = Field(description="The syndrome definitions the counts were made under")
    points: list[CountPoint]

    @classmethod
    def of(cls, published: PublishedSeries, *, definitions_version: str) -> "CountSeries":
        return cls(
            syndrome=published.syndrome,
            source=published.source,
            interval=published.interval,
            dimension=published.dimension,
            starting=published.starting,
            ending=published.ending,
            minimum_count=published.minimum_count,
            withheld=published.withheld,
            definitions_version=definitions_version,
            points=[
                CountPoint(
                    starting=point.starting,
                    total=PublishedCount(value=point.total.value, withheld=point.total.withheld),
                    by_group={
                        name: PublishedCount(value=cell.value, withheld=cell.withheld)
                        for name, cell in point.by_group.items()
                    },
                )
                for point in published.points
            ],
        )


class SyndromeRead(BaseModel):
    """One syndrome definition, as an analyst needs to read it to read the series."""

    key: str
    label: str
    definition: str
    symptoms: list[list[str]] = Field(
        description="Clauses: every clause must be met, and any one symptom meets its clause"
    )
    icd10: list[str] = Field(description="Code prefixes that count as this syndrome")


class SurveillanceDefinitions(BaseModel):
    """The definitions behind every number, named so a series can be read honestly."""

    version: str
    notice: str
    age_bands: list[str]
    minimum_count: int
    syndromes: list[SyndromeRead]


class SignalRead(BaseModel):
    """One recorded alarm, with everything needed to reproduce or disbelieve it."""

    model_config = ConfigDict(from_attributes=True)

    occurred_on: date = Field(description="The day the alarm is about")
    detected_at: datetime = Field(description="When detection ran; the gap is the time to detection")
    syndrome: str
    stream: str = Field(description="triage, encounter, or all for both together")
    detector: str
    observed: int
    expected: float = Field(description="What the detector's baseline expected")
    threshold: float = Field(description="The count at which it would have alarmed")
    statistic: float = Field(description="The method's own statistic, in its own units")
    parameters: str = Field(description="What the detector ran with")
    definitions_version: str


class SignalPage(BaseModel):
    starting: date
    ending: date
    #: Said plainly beside every list of signals, because it is the thing most easily forgotten.
    notice: str = "A signal is a count above a baseline, not an outbreak and not a diagnosis."
    items: list[SignalRead]


class ForecastDay(BaseModel):
    """One forecast day, suppressed on the same rule as a count."""

    on: date
    expected: float | None = Field(None, description="The central forecast; null when withheld")
    lower: int | None = None
    upper: int | None = None
    withheld: str | None = Field(None, description="Why there is no number")


class ForecastAccuracy(BaseModel):
    """How this method has actually done on this series, on days it had not seen."""

    origins: int = Field(description="How many held-out windows were forecast")
    mean_absolute_error: float
    root_mean_square_error: float
    coverage: float = Field(description="Share of actual counts that fell inside the interval")
    claimed_coverage: float


class ForecastRead(BaseModel):
    """What the next days look like if nothing changes — which is not a prediction of an outbreak."""

    syndrome: str
    source: EventSource | None = None
    method: str
    interval: float = Field(description="The central interval, e.g. 0.9")
    horizon: int
    history: int = Field(description="Days of history it was fitted on")
    notice: str = (
        "A forecast is what an uneventful continuation of this series looks like, not a prediction "
        "that an outbreak is coming. The interval leaves out parameter uncertainty, so compare the "
        "coverage it achieved with the coverage it claims."
    )
    accuracy: ForecastAccuracy | None = Field(
        None, description="Null when the series is too short to hold any of it back"
    )
    days: list[ForecastDay]

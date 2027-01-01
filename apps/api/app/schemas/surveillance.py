"""What surveillance looks like from outside the clinic.

Every count here has already been through suppression, so a number is an `int` or it is `null`
with a reason beside it. The reason is part of the contract rather than a nicety: a chart that
cannot tell "nobody came" from "we are not saying" will draw the second as the first.
"""

from datetime import date

from pydantic import BaseModel, Field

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

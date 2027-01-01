"""What surveillance keeps: counts of presentations, with no way back to the people counted.

One row is *one presentation counted under one syndrome*, not one patient and not one visit. A
presentation that matches two syndromes writes two rows, and every presentation also writes a row
under `all_presentations`, which is the denominator the rates need and an indicator in its own
right.

There is no patient id here, no encounter id, no date of birth and no address, by construction
rather than by policy (ADR 0019). `source_digest` is a keyed hash of the visit or assessment the
row came from: it lets the same visit be counted once however many times it is closed, and it is
not a link — there is nothing to join it to.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, DateTime, Float, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin

#: The reserved syndrome every presentation is also counted under. Defined here rather than in the
#: syndrome file because it is not a definition anybody reviews: it is "somebody came in".
ALL_PRESENTATIONS = "all_presentations"


class EventSource(StrEnum):
    """Where a counted presentation came from, which is also how early it was counted."""

    #: A triage interview, which happens before anybody is seen. The early signal.
    TRIAGE = "triage"
    #: A visit a doctor finished and coded. The confirmed one, days later.
    ENCOUNTER = "encounter"


class SurveillanceEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "surveillance_events"
    __table_args__ = (
        # Counted once per syndrome, however often its visit is closed.
        UniqueConstraint("source_digest", "syndrome", name="uq_surveillance_events_source_digest_syndrome"),
        # The query surveillance asks: this syndrome, these days, by district.
        Index("ix_surveillance_events_syndrome_day", "syndrome", "occurred_on"),
        Index("ix_surveillance_events_day_district", "occurred_on", "district"),
    )

    #: The clinic's own date, never a timestamp: a time of day narrows a day's count to a person.
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source: Mapped[EventSource] = mapped_column(String(20), nullable=False)
    #: Keyed hash of the visit or assessment. One way, and nothing to join to.
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    syndrome: Mapped[str] = mapped_column(String(60), nullable=False)
    #: `25-44`, `65+` or `unknown` — the band, never the age.
    age_band: Mapped[str] = mapped_column(String(20), nullable=False)
    #: The district, as far as a location is ever narrowed. `unknown` when no address is recorded.
    district: Mapped[str] = mapped_column(String(40), nullable=False)
    sex: Mapped[str] = mapped_column(String(20), nullable=False)
    #: The triage level, where the presentation had one. Null for a coded visit.
    urgency: Mapped[str | None] = mapped_column(String(20), nullable=True)
    #: Which syndrome definitions counted this, so a count can be read against the file that made
    #: it — the definitions change, and a series counted under two of them is two series.
    definitions_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


#: The stream a signal was raised on, where it is both of them together.
ALL_SOURCES = "all"


class OutbreakSignal(UUIDPrimaryKeyMixin, Base):
    """One detector, one day, one alarm — kept as a record of what a method said.

    A signal is not a claim that there is an outbreak. It is a record that a named method, with
    named parameters, found a named day's count higher than the baseline it was using. Nothing
    here is deleted or revised: a method that alarmed on a Tuesday alarmed on that Tuesday, and a
    system that quietly removes the alarms nobody liked cannot be evaluated (ADR 0021).
    """

    __tablename__ = "outbreak_signals"
    __table_args__ = (
        # One alarm per day, syndrome, stream and detector, however often detection is re-run.
        UniqueConstraint(
            "occurred_on",
            "syndrome",
            "stream",
            "detector",
            name="uq_outbreak_signals_day_syndrome_stream_detector",
        ),
        Index("ix_outbreak_signals_syndrome_day", "syndrome", "occurred_on"),
    )

    #: The day the alarm is *about*, which is not the day it was raised.
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    syndrome: Mapped[str] = mapped_column(String(60), nullable=False)
    #: `triage`, `encounter`, or `all` for both together.
    stream: Mapped[str] = mapped_column(String(20), nullable=False)
    detector: Mapped[str] = mapped_column(String(20), nullable=False)
    #: What was counted, what the baseline expected, and what it would have taken to alarm.
    observed: Mapped[int] = mapped_column(Integer, nullable=False)
    expected: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    #: The method's own statistic, in its own units.
    statistic: Mapped[float] = mapped_column(Float, nullable=False)
    #: The parameters the detector ran with, so the alarm can be reproduced years later.
    parameters: Mapped[str] = mapped_column(String(200), nullable=False)
    #: The syndrome definitions the counts were made under.
    definitions_version: Mapped[str] = mapped_column(String(40), nullable=False)
    #: When detection ran. The gap between this and `occurred_on` is the time to detection.
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

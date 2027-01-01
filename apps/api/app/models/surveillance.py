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

from sqlalchemy import Date, DateTime, Index, String, UniqueConstraint, func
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

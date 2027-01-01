"""Running the detectors over the stored counts, and keeping what they said.

Detection reads the true counts, never the published ones (ADR 0020), and writes a row per alarm
naming the method and the parameters it ran with. Nothing here revises or removes a signal: a
method that alarmed on a Tuesday alarmed on that Tuesday, and a system that quietly drops the
alarms nobody liked cannot be evaluated (ADR 0021).

Every syndrome is run on three streams — the triage interviews alone, the coded visits alone, and
both together. The first is the early warning, the second the confirmation, and the third is what
an analyst usually wants to look at. They disagree, and the disagreement is a finding rather than
a bug to smooth over.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.surveillance import (
    ALL_PRESENTATIONS,
    ALL_SOURCES,
    EventSource,
    OutbreakSignal,
    SurveillanceEvent,
)
from app.services import counts
from app.services.detection import Detector, Observation, Score, describe, run_all
from app.services.syndromes import SyndromeCatalogue, get_syndromes

#: Days of history read behind the day being judged. Five weeks plus a week, so that the weekday
#: baseline has its five same-weekdays and the seven-day ones have a full baseline on the first.
LEAD_IN_DAYS = 42

#: Every stream a syndrome is watched on.
STREAMS: tuple[str, ...] = (ALL_SOURCES, EventSource.TRIAGE.value, EventSource.ENCOUNTER.value)


@dataclass(frozen=True, slots=True)
class Raised:
    """One alarm, before it is written. Flat on purpose: this is what the row will hold."""

    occurred_on: date
    syndrome: str
    stream: str
    detector: Detector
    score: Score


@dataclass(frozen=True, slots=True)
class Run:
    """What one run of detection did. Returned so a script or a test can say so out loud."""

    on: date
    scored: int
    alarms: int
    written: int

    @property
    def already_known(self) -> int:
        return self.alarms - self.written


def detect(
    db: Session,
    *,
    on: date,
    catalogue: SyndromeCatalogue | None = None,
    syndromes: Iterable[str] | None = None,
) -> Run:
    """Run every detector on every syndrome and stream for one day, and record the alarms.

    Re-running a day is safe and changes nothing: an alarm already recorded for that day, syndrome,
    stream and detector is left exactly as it was first written.
    """
    catalogue = catalogue or get_syndromes()
    watched = tuple(syndromes) if syndromes is not None else (ALL_PRESENTATIONS, *catalogue.keys)

    # A day before the clinic was recording is not a day with nobody on it, and a baseline of
    # invented zeros is how a new system alarms on its own first week. Each stream is read back
    # only as far as it has been recording.
    since = {stream: recording_since(db, stream) for stream in STREAMS}

    scored = 0
    raised: list[Raised] = []
    for syndrome in watched:
        for stream in STREAMS:
            series = _series(db, syndrome=syndrome, stream=stream, on=on, since=since[stream])
            if not series:
                continue
            for detector, scores in run_all(series).items():
                today = scores[-1]
                scored += today.scored
                if today.alarm:
                    raised.append(
                        Raised(
                            occurred_on=on,
                            syndrome=syndrome,
                            stream=stream,
                            detector=detector,
                            score=today,
                        )
                    )

    written = sum(record(db, alarm, definitions_version=catalogue.version) for alarm in raised)
    return Run(on=on, scored=scored, alarms=len(raised), written=written)


def detect_over(
    db: Session,
    *,
    starting: date,
    ending: date,
    catalogue: SyndromeCatalogue | None = None,
) -> tuple[Run, ...]:
    """Run detection for each day of a span, oldest first.

    Used to backfill a clinic that has data but no signals, and by the experiments, which need the
    same day judged the way it would have been judged on the day.
    """
    if ending < starting:
        raise ValueError("the span ends before it starts")
    catalogue = catalogue or get_syndromes()
    day = starting
    runs: list[Run] = []
    while day <= ending:
        runs.append(detect(db, on=day, catalogue=catalogue))
        day += timedelta(days=1)
    return tuple(runs)


def record(db: Session, alarm: Raised, *, definitions_version: str) -> bool:
    """Write one alarm unless it is already there. Returns whether a row was added."""
    score = alarm.score
    if score.statistic is None or score.expected is None or score.threshold is None:
        raise ValueError("an unscored day cannot be an alarm")
    existing = db.scalar(
        select(OutbreakSignal.id).where(
            OutbreakSignal.occurred_on == alarm.occurred_on,
            OutbreakSignal.syndrome == alarm.syndrome,
            OutbreakSignal.stream == alarm.stream,
            OutbreakSignal.detector == alarm.detector.value,
        )
    )
    if existing is not None:
        return False
    db.add(
        OutbreakSignal(
            occurred_on=alarm.occurred_on,
            syndrome=alarm.syndrome,
            stream=alarm.stream,
            detector=alarm.detector.value,
            observed=score.count,
            expected=score.expected,
            threshold=score.threshold,
            statistic=score.statistic,
            parameters=describe(alarm.detector),
            definitions_version=definitions_version,
        )
    )
    db.flush()
    return True


def signals(
    db: Session,
    *,
    starting: date,
    ending: date,
    syndrome: str | None = None,
    stream: str | None = None,
    detector: Detector | None = None,
) -> Sequence[OutbreakSignal]:
    """Recorded signals over a span, most recent day first.

    A signal holds a count, so it is read by the analyst and nobody else. It is a count of at
    least the detector's threshold, which is well above the publishable minimum in any series
    quiet enough to alarm — but it is still a count, and that is why this is not public.
    """
    statement = select(OutbreakSignal).where(
        OutbreakSignal.occurred_on >= starting,
        OutbreakSignal.occurred_on <= ending,
    )
    if syndrome is not None:
        statement = statement.where(OutbreakSignal.syndrome == syndrome)
    if stream is not None:
        statement = statement.where(OutbreakSignal.stream == stream)
    if detector is not None:
        statement = statement.where(OutbreakSignal.detector == detector.value)
    statement = statement.order_by(
        OutbreakSignal.occurred_on.desc(),
        OutbreakSignal.syndrome,
        OutbreakSignal.stream,
        OutbreakSignal.detector,
    )
    return db.scalars(statement).all()


def recording_since(db: Session, stream: str) -> date | None:
    """The first day this stream recorded anything, or `None` if it never has.

    Not the first day of the series: the first day there *was* a series. The triage stream and the
    coded stream start on different days, and each is judged only against its own history.
    """
    statement = select(func.min(SurveillanceEvent.occurred_on))
    if stream != ALL_SOURCES:
        statement = statement.where(SurveillanceEvent.source == EventSource(stream))
    return db.scalar(statement)


def _series(db: Session, *, syndrome: str, stream: str, on: date, since: date | None) -> list[Observation]:
    """The lead-in and the day itself, as the detectors want it: dense, oldest first.

    Shorter than the full lead-in where the stream has not been recording that long, which leaves
    the detectors without a baseline and therefore without an opinion. That is the intended answer
    for a clinic's first weeks.
    """
    if since is None or since > on:
        return []
    source = None if stream == ALL_SOURCES else EventSource(stream)
    counted = counts.series(
        db,
        syndrome=syndrome,
        starting=max(on - timedelta(days=LEAD_IN_DAYS), since),
        ending=on,
        source=source,
    )
    return [Observation(on=point.starting, count=point.total) for point in counted.points]

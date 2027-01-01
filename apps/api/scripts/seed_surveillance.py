"""Fill the surveillance tables with a demonstrable year, and run detection over it.

A real clinic's surveillance makes for a dull demonstration: months of five a day and nothing to
find. This writes a generated history instead — the same simulator E3 is measured with
(`app.services.simulation`) — so the analyst's screens have a baseline, a weekend pattern and one
outbreak to look at.

**Everything it writes is fabricated.** The rows are de-identified by construction like any other
surveillance row (ADR 0019), but they describe nobody: the digests are random, the districts and
age bands are drawn from a list, and the counts come from a Poisson generator. Nothing here is
evidence about anything.

Safe to run repeatedly: it writes nothing if the table already holds events in the span.

Usage:
    python -m scripts.seed_surveillance [--days 240] [--seed 7] [--force]
"""

import argparse
import uuid
from datetime import date, timedelta

import numpy as np
from sqlalchemy import func, select

from app.core.time import utc_now
from app.db.session import SessionLocal
from app.models.surveillance import ALL_PRESENTATIONS, EventSource, SurveillanceEvent
from app.services import signals
from app.services.scheduling import local_date
from app.services.simulation import Baseline, Outbreak, Shape, simulate
from app.services.syndromes import get_syndromes

#: Fictional districts, in the fictional town the demonstration clinic is in.
DISTRICTS = ("SW1", "SW2", "NE4", "RV9", "unknown")
SEXES = ("female", "male", "other")
URGENCIES = ("routine", "soon", "urgent", "emergency")

#: How many days of detection to run at the end, so the screens have signals on them. Running
#: detection over a whole year would take minutes and teach nothing extra.
DETECT_LAST = 45


def parse(arguments: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=240, help="Days of history to write")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--force", action="store_true", help="Write even if events already exist")
    parser.add_argument("--no-detect", action="store_true", help="Skip the detection pass")
    return parser.parse_args(arguments)


def main(arguments: list[str] | None = None) -> int:
    parsed = parse(arguments)
    catalogue = get_syndromes()
    today = local_date(utc_now())
    first = today - timedelta(days=parsed.days - 1)
    generator = np.random.default_rng(parsed.seed)

    with SessionLocal() as session:
        existing = session.scalar(
            select(func.count()).select_from(SurveillanceEvent).where(SurveillanceEvent.occurred_on >= first)
        )
        if existing and not parsed.force:
            print(f"{existing} surveillance events already cover this span; nothing written.")
            return 0

        written = 0
        # `all_presentations` is written from the clinic's whole attendance; each syndrome is a
        # share of it, with one of them given an outbreak to find.
        plans: list[tuple[str, float, Outbreak | None]] = [(ALL_PRESENTATIONS, 14.0, None)]
        outbreak_on = parsed.days - 30
        for index, key in enumerate(catalogue.keys):
            outbreak = (
                Outbreak(starting_day=outbreak_on, days=12, shape=Shape.EPIDEMIC, magnitude=2.0) if index == 0 else None
            )
            plans.append((key, 3.5 - 0.3 * index, outbreak))

        for plan, (key, mean, outbreak) in enumerate(plans):
            series = simulate(
                days=parsed.days,
                baseline=Baseline(daily_mean=max(mean, 1.0)),
                # Seeded from the plan's position, not from a hash of its name: Python salts
                # string hashing per process, so a name-derived seed is not reproducible.
                seed=parsed.seed + 101 * plan,
                outbreak=outbreak,
                first_weekday=first.weekday(),
            )
            for offset, count in enumerate(series.counts):
                day = first + timedelta(days=offset)
                for _ in range(count):
                    session.add(_event(generator, day=day, syndrome=key, catalogue_version=catalogue.version))
                    written += 1
            session.flush()

        session.commit()
        print(f"Wrote {written} fabricated surveillance events from {first} to {today}.")
        print(f"  An outbreak of {catalogue.keys[0]} begins on {first + timedelta(days=outbreak_on)}.")

        if parsed.no_detect:
            return 0
        runs = signals.detect_over(
            session,
            starting=today - timedelta(days=DETECT_LAST),
            ending=today,
            catalogue=catalogue,
        )
        session.commit()

    raised = sum(run.written for run in runs)
    print(f"Detection over the last {DETECT_LAST} days recorded {raised} alarm(s).")
    return 0


def _event(generator, *, day: date, syndrome: str, catalogue_version: str) -> SurveillanceEvent:
    """One fabricated presentation. The digest is random: it points at nothing, because there is
    nothing to point at."""
    triage = bool(generator.random() < 0.45)
    return SurveillanceEvent(
        occurred_on=day,
        source=EventSource.TRIAGE if triage else EventSource.ENCOUNTER,
        source_digest=uuid.uuid4().hex * 2,
        syndrome=syndrome,
        age_band=str(generator.choice(get_syndromes().bands)),
        # An interview happens before anybody is identified, so it has no district and no sex.
        district="unknown" if triage else str(generator.choice(DISTRICTS)),
        sex="unknown" if triage else str(generator.choice(SEXES)),
        urgency=str(generator.choice(URGENCIES)) if triage else None,
        definitions_version=catalogue_version,
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

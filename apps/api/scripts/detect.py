"""Run the outbreak detectors over the recorded counts. Safe to run repeatedly.

Detection is a batch job, not something an HTTP request does: it reads six weeks of history for
every syndrome on every stream, and the answer for a day does not change once the day is over.
Re-running a day writes nothing new — an alarm already recorded is left exactly as first written
(ADR 0021).

Usage:
    python -m scripts.detect                       # yesterday, which is the last complete day
    python -m scripts.detect --on 2027-01-14
    python -m scripts.detect --from 2026-12-01 --to 2027-01-14    # backfill, oldest first
"""

import argparse
from datetime import date, timedelta

from app.core.time import utc_now
from app.db.session import SessionLocal
from app.services import signals
from app.services.scheduling import local_date
from app.services.syndromes import get_syndromes


def parse(arguments: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--on", type=date.fromisoformat, help="One day (default: yesterday)")
    parser.add_argument("--from", dest="starting", type=date.fromisoformat, help="First day of a span")
    parser.add_argument("--to", dest="ending", type=date.fromisoformat, help="Last day of a span")
    parsed = parser.parse_args(arguments)
    if parsed.on and (parsed.starting or parsed.ending):
        parser.error("--on is one day; --from and --to are a span")
    if bool(parsed.starting) != bool(parsed.ending):
        parser.error("--from and --to go together")
    return parsed


def main(arguments: list[str] | None = None) -> int:
    parsed = parse(arguments)
    catalogue = get_syndromes()
    yesterday = local_date(utc_now()) - timedelta(days=1)

    with SessionLocal() as session:
        if parsed.starting:
            runs = signals.detect_over(session, starting=parsed.starting, ending=parsed.ending, catalogue=catalogue)
        else:
            runs = (signals.detect(session, on=parsed.on or yesterday, catalogue=catalogue),)
        session.commit()

    scored = sum(run.scored for run in runs)
    alarms = sum(run.alarms for run in runs)
    written = sum(run.written for run in runs)
    span = f"{runs[0].on} to {runs[-1].on}" if len(runs) > 1 else str(runs[0].on)
    print(f"definitions {catalogue.version}: {span}")
    print(f"{scored} day-scores, {alarms} alarms, {written} newly recorded")
    for run in runs:
        if run.alarms:
            print(f"  {run.on}: {run.alarms} alarm(s), {run.written} new")
    if not alarms:
        print("  nothing above a baseline — which is most days, and is the point")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

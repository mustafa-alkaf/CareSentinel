"""Run E3: every detector against simulated outbreaks, on true counts and on published ones.

Usage:
    python -m scripts.evaluate_detection [--runs N] [--minimum-count N] [--report PATH]

No database and no model: the series are generated, seeded, so the same command gives the same
numbers. The protocol and the results are written up in docs/e3-detection.md.
"""

import argparse
import json
from pathlib import Path

from app.core.config import get_settings
from app.services import e3
from app.services.detection import Detector
from app.services.syndromes import get_syndromes


def main(arguments: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=200, help="Simulated series per scenario per arm")
    parser.add_argument(
        "--minimum-count",
        type=int,
        default=None,
        help="Publishable minimum (default: the reviewed definitions file's)",
    )
    parser.add_argument("--report", type=Path, default=settings.E3_REPORT_PATH)
    parsed = parser.parse_args(arguments)
    minimum = parsed.minimum_count if parsed.minimum_count is not None else get_syndromes().privacy.minimum_count

    report = e3.run(runs=parsed.runs, minimum_count=minimum)
    parsed.report.parent.mkdir(parents=True, exist_ok=True)
    parsed.report.write_text(json.dumps(report.as_dict(), indent=2) + "\n")

    print(f"{parsed.runs} simulated series per scenario per arm; publishable minimum {minimum}.")
    print(report.table())

    print("\nWhat suppression cost, on the rare syndrome where it bites:")
    for scenario in ("rare syndrome, control", "rare syndrome, step"):
        print(f"\n  {scenario}")
        for detector in Detector:
            true = report.of(scenario, e3.TRUE_COUNTS).of(detector)
            shown = report.of(scenario, e3.PUBLISHED_COUNTS).of(detector)
            if true.false_alarms_per_month is None or shown.false_alarms_per_month is None:
                continue
            change = shown.false_alarms_per_month - true.false_alarms_per_month
            print(
                f"    {detector.value:<13} false alarms/month {true.false_alarms_per_month:5.2f} -> "
                f"{shown.false_alarms_per_month:5.2f} ({change:+.2f})"
            )
    print(f"\nReport written to {parsed.report}.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

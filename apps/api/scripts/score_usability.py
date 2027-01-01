"""Score an E5 usability study from the per-participant response files.

    python -m scripts.score_usability --responses ../../data/usability/responses
    python -m scripts.score_usability --responses … --report ../../docs/experiments/e5-usability.json

Reads every `*.json` in the directory, refuses any that cannot be scored, and writes one report.
It will not invent a study: with no responses it says so and exits non-zero, because an E5 section
with no participants is an honest gap and an E5 section with made-up participants is misconduct.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.services.usability import InvalidResponse, read_participant, score_study

HERE = Path(__file__).resolve().parents[3]
DEFAULT_RESPONSES = HERE / "data" / "usability" / "responses"
DEFAULT_TASKS = HERE / "data" / "usability" / "tasks.json"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--responses", type=Path, default=DEFAULT_RESPONSES, help="Directory of response files")
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="The task scenarios these responses cover")
    parser.add_argument("--report", type=Path, default=None, help="Write the report as JSON here")
    parser.add_argument(
        "--include-examples",
        action="store_true",
        help="Include files marked as examples. For testing the script, never for a reported result.",
    )
    return parser.parse_args(argv)


def _band(interval: dict[str, float], unit: str = "%") -> str:
    """An estimate with its interval, or without one when a single observation has no interval."""
    if interval["low"] != interval["low"]:  # nan
        return f"{interval['estimate']:.0f}{unit} (one response, no interval)"
    return f"{interval['estimate']:.0f}{unit} ({interval['low']:.0f}–{interval['high']:.0f})"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if not args.responses.is_dir():
        print(f"No response directory at {args.responses}.", file=sys.stderr)
        print("Run the study first: docs/e5-usability.md has the protocol and the file format.", file=sys.stderr)
        return 1

    participants = []
    examples_skipped = 0
    for path in sorted(args.responses.glob("*.json")):
        document = json.loads(path.read_text())
        if document.get("example") and not args.include_examples:
            examples_skipped += 1
            continue
        try:
            participants.append(read_participant(document))
        except InvalidResponse as refused:
            print(f"{path.name}: {refused}", file=sys.stderr)
            return 1

    if not participants:
        print(f"No usable responses in {args.responses}.", file=sys.stderr)
        if examples_skipped:
            print(f"({examples_skipped} example file(s) ignored; --include-examples to score them.)", file=sys.stderr)
        print("E5 needs real participants. Nothing here will invent them.", file=sys.stderr)
        return 1

    report = score_study(participants)
    report["tasks_version"] = json.loads(args.tasks.read_text())["version"] if args.tasks.exists() else None

    people = report["participants"]
    print(f"{people} participant{'' if people == 1 else 's'}, {report['task_attempts']} task attempts.")
    print(f"Overall task completion: {_band(report['completion_percent'])}")
    if report["sus"]:
        mean = report["sus"]["mean"]
        print(f"SUS: mean {_band(mean, unit='')}, grade {report['sus']['grade']}")
        print("     Read against a published mean of 68. Not a percentage.")
    print()
    print(f"{'Task':5} {'n':>3} {'ok':>3} {'help':>5} {'fail':>5} {'completion':>18} {'seconds':>8} {'ease':>6}")
    print("-" * 57)
    for task in report["tasks"]:
        seconds = f"{task['seconds']['estimate']:.0f}" if task["seconds"] else "-"
        ease = f"{task['ease_1_to_7']['estimate']:.1f}" if task["ease_1_to_7"] else "-"
        print(
            f"{task['task']:5} {task['attempts']:3d} {task['success']:3d} {task['assisted']:5d} "
            f"{task['failure']:5d} {_band(task['completion_percent']):>18} {seconds:>8} {ease:>6}"
        )

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
        print(f"\nWrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

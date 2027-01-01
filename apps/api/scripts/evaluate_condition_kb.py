"""Measure the condition ranking against DDXPlus's held-out patients — experiment E6.

    python -m scripts.evaluate_condition_kb --split validate --limit 20000 --sweep
    python -m scripts.evaluate_condition_kb --split test --out ../../docs/experiments/e6-test.json

Sweeping happens on **validate**; the number anybody quotes comes from **test**, run once with the
setting the sweep chose. Running the sweep on test and reporting the best cell is how a held-out
split stops being held out.
"""

import argparse
import json
import platform
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from app.ml.condition_kb import get_knowledge_base
from app.services.condition_eval import (
    WRONG_ANSWER_COST,
    coverage,
    default_grid,
    divergence_grid,
    evaluate,
    how_many_findings_it_takes,
    read_patients,
    sweep,
)

#: The regime the product is actually used in. A person types a few symptoms; they do not complete
#: a twenty-question interview, so that is what the thresholds are chosen against.
TUNING_REGIME_FINDINGS = 3

SPLITS = {
    "train": "release_train_patients",
    "validate": "release_validate_patients",
    "test": "release_test_patients",
}

CAVEAT = (
    "DDXPlus supplied this knowledge base's prevalence priors and most of its likelihoods, so its "
    "held-out split measures whether the ranking recovers the process that generated it. The "
    "patients are synthetic, produced by a rule-based simulator; no real person and no real case "
    "mix is in here. The 41 conditions that came from the profile-based source do not appear in "
    "these patients at all, so none of these numbers say anything about them. A number here is "
    "evidence the arithmetic works and that one setting beats another. It is not evidence that the "
    "thing works on patients."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=sorted(SPLITS), default="validate")
    parser.add_argument(
        "--raw",
        type=Path,
        default=Path(__file__).resolve().parents[3] / ".data" / "conditions-raw" / "ddxplus",
        help="where fetch_conditions.py put the DDXPlus release",
    )
    parser.add_argument("--limit", type=int, default=None, help="read only this many patients")
    parser.add_argument("--sweep", action="store_true", help="also sweep the thresholds (validate only)")
    parser.add_argument("--out", type=Path, default=None, help="write the report as JSON here")
    args = parser.parse_args(argv)

    path = args.raw / SPLITS[args.split]
    if not path.exists():
        parser.error(f"{path} is missing — run `python -m scripts.fetch_conditions` first")
    if args.sweep and args.split == "test":
        parser.error("refusing to sweep on the test split: sweep on validate, then run test once")

    base = get_knowledge_base()
    print(f"▸ reading {args.split} from {path}", file=sys.stderr)
    patients = list(read_patients(path, limit=args.limit))
    print(f"  {len(patients):,} patients", file=sys.stderr)

    report: dict[str, object] = {
        "experiment": "E6",
        "question": "Do the hand-set thresholds in the condition ranking survive contact with held-out patients?",
        "split": args.split,
        "patients_read": len(patients),
        "recorded_at": datetime.now(UTC).isoformat(),
        "python": platform.python_version(),
        "knowledge_base": base.built_from,
        "caveat": CAVEAT,
        "coverage": coverage(patients, knowledge_base=base),
    }

    print("▸ full recorded interview", file=sys.stderr)
    report["full_interview"] = evaluate(patients, knowledge_base=base).as_dict()

    print("▸ accuracy by how much the patient has said", file=sys.stderr)
    report["by_findings_given"] = how_many_findings_it_takes(patients, knowledge_base=base)

    if args.sweep:
        grid = default_grid()
        print(f"▸ sweeping {len(grid)} likelihood settings at {TUNING_REGIME_FINDINGS} findings", file=sys.stderr)
        likelihood = sweep(patients, knowledge_base=base, grid=grid, findings_limit=TUNING_REGIME_FINDINGS)
        best = likelihood[0]
        report["likelihood_sweep"] = {
            "selection_regime_findings": TUNING_REGIME_FINDINGS,
            "wrong_answer_cost": WRONG_ANSWER_COST,
            "settings_tried": len(grid),
            "best": _cell(best),
            "all": [_cell(result) for result in likelihood],
        }

        thresholds = divergence_grid(best.tuning)
        print(f"▸ sweeping {len(thresholds)} abstention thresholds", file=sys.stderr)
        # Abstention is judged across the regimes it has to work in at once: a threshold that only
        # looks right when the patient has said three things is not a threshold, it is a coincidence.
        report["abstention_sweep"] = {
            str(given): [
                _cell(result) for result in sweep(patients, knowledge_base=base, grid=thresholds, findings_limit=given)
            ]
            for given in (1, 2, 3, 5)
        }

    text = json.dumps(report, indent=2, default=str)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"▸ wrote {args.out}", file=sys.stderr)
    else:
        print(text)
    _summarise(report)
    return 0


def _cell(result: object) -> dict[str, object]:
    from app.services.condition_eval import SweepResult

    assert isinstance(result, SweepResult)
    return {
        "tuning": asdict(result.tuning),
        "selection_score": round(result.selection_score, 4),
        "selection_score_top_3": round(result.selection_score_top_3, 4),
        **result.risk_coverage(),
        "answered": result.report.answered,
        "abstained": result.report.abstained,
        "top_1": result.report.top1,
        "top_3": result.report.top3,
    }


def _summarise(report: dict[str, object]) -> None:
    rows = report.get("by_findings_given")
    if not isinstance(rows, list):
        return
    print("\n  findings  abstained  answered   top-1   top-3", file=sys.stderr)
    for row in rows:
        print(
            f"  {row['findings_given']:>8}  {row['abstained']:>9.2f}  {row['answered']:>8,}"
            f"  {row['top_1_when_answered']:>6.3f}  {row['top_3_when_answered']:>6.3f}",
            file=sys.stderr,
        )
    print(f"\n  {report['caveat']}\n", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())

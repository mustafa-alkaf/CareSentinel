"""Run E1: five triage arms over the clinical vignettes, scored on under-triage above all.

Usage:
    python -m scripts.evaluate_triage [--model PATH] [--report PATH] [--failures]

Needs a trained model: run `python -m scripts.train_symptom_model` (or `make train`) first. The
protocol and the results are written up in docs/e1-triage.md.
"""

import argparse
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.ml.artifacts import disease_labels, load_model
from app.ml.bundle import load_bundle
from app.ml.e1 import BaselineRanker, ExperimentReport, e1_arms, rankers_for, run_experiment
from app.ml.vignettes import get_vignettes
from app.models.assessment import UrgencyLevel


def _failures(report: ExperimentReport) -> None:
    """Every under-triaged vignette, arm by arm, because those are the ones worth reading."""
    for arm in report.arms:
        missed = [outcome for outcome in arm.outcomes if outcome.bands < 0]
        print(f"\n{arm.name}: {len(missed)} under-triaged")
        for outcome in sorted(missed, key=lambda item: item.bands):
            critical = " (CRITICAL)" if outcome.reference is UrgencyLevel.EMERGENCY and outcome.bands <= -2 else ""
            differential = ", ".join(outcome.differential) or "nothing"
            print(
                f"  {outcome.vignette_id:<28} {outcome.reference.value:>9} -> {outcome.answered.value:<9}"
                f" by {outcome.decided_by:<10} [{differential}]{critical}"
            )


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", type=Path, default=settings.SYMPTOM_MODEL_PATH)
    parser.add_argument("--report", type=Path, default=settings.E1_REPORT_PATH)
    parser.add_argument("--failures", action="store_true", help="List every under-triaged vignette")
    args = parser.parse_args()

    if not args.model.exists():
        print(
            f"No trained model at {args.model}. Run `python -m scripts.train_symptom_model` first.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    bundle = load_bundle(args.model)
    baseline = BaselineRanker(load_model(), disease_labels())
    vignettes = get_vignettes()
    report = run_experiment(vignettes, e1_arms(), rankers_for(bundle, baseline))

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report.as_dict(), indent=2) + "\n")

    counts = report.vignettes["by_reference_level"]
    assert isinstance(counts, dict)
    print(
        f"{report.vignettes['count']} vignettes "
        f"({', '.join(f'{count} {level}' for level, count in counts.items())}); "
        f"{report.vignettes['with_a_dataset_expressible_diagnosis']} have a diagnosis the dataset can express."
    )
    print(f"Model: {bundle.model_name} {bundle.model_version}\n")
    print(report.table())
    print("\nDiagnosis, over the vignettes whose diagnosis the dataset can express:\n")
    for result in report.diagnosis:
        print(f"  {result.ranker:<20} top-1 {result.top1:.3f}  top-3 {result.top3:.3f}  (n={result.scored})")
    if args.failures:
        _failures(report)
    print(f"\nReport written to {args.report}.")


if __name__ == "__main__":
    main()

"""Retrain the symptom model: compare candidates over distinct symptom profiles, calibrate, save.

Usage:
    python -m scripts.train_symptom_model [--output PATH] [--report PATH]
                                          [--folds N] [--repeats N] [--only NAME ...]
                                          [--register]

The protocol, and the reason the clean dataset cannot decide anything, are in app/ml/pipeline.py
and docs/symptom-model.md. The run is reproducible: the same data and seed give the same model
and the same numbers.
"""

import argparse
import json
import math
from pathlib import Path

from app.core.config import get_settings
from app.ml.bundle import save_bundle
from app.ml.perturbation import SELECTION_SCENARIO
from app.ml.pipeline import CV_FOLDS, CV_REPEATS, TrainingReport, candidates, train_symptom_model


def _summarise(report: TrainingReport) -> None:
    dataset = report.dataset
    print(
        f"Dataset: {dataset.rows} rows collapse to {dataset.profiles} distinct symptom profiles "
        f"over {dataset.classes} conditions ({dataset.duplicate_rows_removed} duplicate rows removed)."
    )
    if dataset.dead_features:
        print(f"Columns that are always zero and carry no signal: {', '.join(dataset.dead_features)}.")
    print("\nTop-1 accuracy by reporting scenario (mean ± standard deviation over folds):\n")
    print(report.table("top1"))
    print("\nTop-3 accuracy:\n")
    print(report.table("top3"))

    print("\nCalibration of the selected model (* is the one saved):\n")
    print(report.calibration_table())

    clean = report.final["clean"]
    chosen = report.final[SELECTION_SCENARIO]
    print(
        f"\nSelected {report.selected} on the {SELECTION_SCENARIO!r} scenario, "
        f"calibration {report.calibration!r}:"
        f"\n  clean       top-1 {clean.top1[0]:.3f} ±{clean.top1[1]:.3f}, top-3 {clean.top3[0]:.3f}"
        f"\n  {SELECTION_SCENARIO:<12}top-1 {chosen.top1[0]:.3f} ±{chosen.top1[1]:.3f}, "
        f"top-3 {chosen.top3[0]:.3f}, top-5 {chosen.top5[0]:.3f}"
    )
    if not math.isnan(chosen.expected_calibration_error[0]):
        print(f"  calibration error {chosen.expected_calibration_error[0]:.3f}, Brier {chosen.brier[0]:.3f}")
    baseline = report.baseline
    print(
        f"\nPublished baseline recipe: {baseline.published_row_split_accuracy:.3f} on its own row-level split; "
        f"over distinct profiles {baseline.profile_scenarios['clean'].top1[0]:.3f} clean and "
        f"{baseline.profile_scenarios[SELECTION_SCENARIO].top1[0]:.3f} under {SELECTION_SCENARIO!r}."
    )


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=settings.SYMPTOM_MODEL_PATH)
    parser.add_argument("--report", type=Path, default=settings.SYMPTOM_MODEL_REPORT_PATH)
    parser.add_argument("--folds", type=int, default=CV_FOLDS)
    parser.add_argument("--repeats", type=int, default=CV_REPEATS)
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="NAME",
        choices=[candidate.name for candidate in candidates()],
        help="Compare only these candidates (default: all of them)",
    )
    parser.add_argument("--register", action="store_true", help="Record the run in the model registry")
    args = parser.parse_args()

    bundle, report = train_symptom_model(
        settings.SYMPTOM_DATA_DIR, folds=args.folds, repeats=args.repeats, only=args.only
    )
    digest = save_bundle(bundle, args.output)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps({**report.as_dict(), "artifact_sha256": digest}, indent=2) + "\n")

    _summarise(report)
    print(f"\nModel written to {args.output} (sha256 {digest[:12]}); report in {args.report}.")

    if args.register:
        from app.db.session import SessionLocal
        from app.ml.registry import register

        with SessionLocal() as db:
            registration = register(db, bundle, report, args.output, digest)
            db.commit()
        print(
            f"Registered dataset {registration.dataset_version_id} and model {registration.model_version_id} "
            f"(dataset {'created' if registration.created_dataset else 'updated'}, "
            f"model {'created' if registration.created_model else 'updated'})."
        )


if __name__ == "__main__":
    main()

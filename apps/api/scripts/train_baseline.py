"""Train the baseline symptom classifier from the repository dataset.

Usage: python -m scripts.train_baseline [--output PATH]
"""

import argparse
from pathlib import Path

from app.core.config import get_settings
from app.ml.training import save_model, train_baseline


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=settings.BASELINE_MODEL_PATH)
    args = parser.parse_args()
    result = train_baseline(settings.SYMPTOM_DATA_DIR)
    digest = save_model(result.model, args.output)
    print(
        f"Baseline model written to {args.output}: {len(result.model.classes_)} classes, "
        f"{result.training_rows} training rows, held-out accuracy {result.held_out_accuracy:.3f} "
        f"(inflated by duplicated rows), sha256 {digest[:12]}"
    )


if __name__ == "__main__":
    main()

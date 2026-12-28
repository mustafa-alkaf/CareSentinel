"""Reproducible training of the baseline symptom classifier.

The baseline is deliberately simple and follows the recipe most commonly published for this
dataset: a linear support vector classifier fitted on a 70/30 split (seed 20) of the one-hot
symptom matrix. Later phases are evaluated against it, so it must be rebuildable from the
repository alone. The held-out score is not a meaningful accuracy: the dataset repeats the same
rows many times, so the test split overlaps the training split (see docs/baseline-model.md).
"""

import hashlib
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd  # type: ignore[import-untyped]
from sklearn.model_selection import train_test_split  # type: ignore[import-untyped]
from sklearn.svm import SVC  # type: ignore[import-untyped]

TARGET_COLUMN = "prognosis"
TEST_SIZE = 0.3
SPLIT_SEED = 20


def load_training_frame(data_dir: Path) -> pd.DataFrame:
    # pandas renames the dataset's duplicated "fluid_overload" header to "fluid_overload.1";
    # inference relies on exactly these feature names.
    return pd.read_csv(data_dir / "Training.csv", encoding="utf-8-sig")


@dataclass(frozen=True)
class TrainingResult:
    model: Any
    held_out_accuracy: float
    training_rows: int
    held_out_rows: int


def train_baseline(data_dir: Path) -> TrainingResult:
    frame = load_training_frame(data_dir)
    features = frame.drop(columns=[TARGET_COLUMN])
    labels = sorted(frame[TARGET_COLUMN].unique())
    # Classes are indices into the sorted label list, which inference maps back to names.
    targets = frame[TARGET_COLUMN].map({label: index for index, label in enumerate(labels)})
    x_train, x_test, y_train, y_test = train_test_split(features, targets, test_size=TEST_SIZE, random_state=SPLIT_SEED)
    model = SVC(kernel="linear")
    model.fit(x_train, y_train)
    return TrainingResult(model, float(model.score(x_test, y_test)), len(x_train), len(x_test))


def save_model(model: Any, path: Path) -> str:
    """Write the model atomically and return its SHA-256 digest."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = pickle.dumps(model, protocol=pickle.HIGHEST_PROTOCOL)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(path)
    return hashlib.sha256(payload).hexdigest()

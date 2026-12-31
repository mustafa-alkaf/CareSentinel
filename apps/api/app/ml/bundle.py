"""The trained symptom model as a self-describing artifact.

The baseline is a bare estimator whose class labels live in a separate CSV read at inference
time (app/ml/artifacts.py). That coupling is fine for one fixed baseline and wrong for a model
that will be retrained, compared and swapped. A bundle carries its own feature order, its own
labels, the dataset it was fitted on and the metrics it earned, so a prediction can always say
which model and which data produced it.
"""

import hashlib
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd  # type: ignore[import-untyped]

from app.ml.dataset import vector_for

# Below this, a class is not part of the differential; see SymptomModelBundle.top.
MINIMUM_PROBABILITY = 0.001


@dataclass(frozen=True)
class Candidate:
    """One ranked possibility, with the probability the model gives it."""

    label: str
    probability: float
    rank: int


@dataclass(frozen=True)
class SymptomModelBundle:
    estimator: Any
    feature_names: tuple[str, ...]
    labels: tuple[str, ...]
    model_name: str
    model_version: str
    dataset_version: str
    dataset_sha256: str
    sklearn_version: str
    # "none", "sigmoid" or "isotonic": which calibration the run found actually helped.
    calibration: str
    metrics: dict[str, object] = field(default_factory=dict)

    @property
    def calibrated(self) -> bool:
        return self.calibration != "none"

    def probabilities(self, symptoms: list[str]) -> np.ndarray:
        """Class probabilities for one presentation, in label order."""
        frame = pd.DataFrame([vector_for(symptoms, self.feature_names)], columns=list(self.feature_names))
        return np.asarray(self.estimator.predict_proba(frame))[0]

    def top(self, symptoms: list[str], k: int = 5, minimum: float = MINIMUM_PROBABILITY) -> tuple[Candidate, ...]:
        """The k most likely conditions, most likely first.

        Conditions the model gives no real weight to are left out rather than padded in to reach
        k. Isotonic calibration in particular drives most classes to exactly zero, and a zero is
        not a differential: showing it would read as "we considered this" when nothing did.
        """
        probabilities = self.probabilities(symptoms)
        order = np.argsort(-probabilities, kind="stable")[:k]
        return tuple(
            Candidate(label=self.labels[int(index)], probability=float(probabilities[index]), rank=rank)
            for rank, index in enumerate(order, start=1)
            if probabilities[index] >= minimum
        )

    def describe(self) -> dict[str, object]:
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "dataset_version": self.dataset_version,
            "dataset_sha256": self.dataset_sha256,
            "sklearn_version": self.sklearn_version,
            "calibration": self.calibration,
            "classes": len(self.labels),
            "features": len(self.feature_names),
        }


def save_bundle(bundle: SymptomModelBundle, path: Path) -> str:
    """Write the bundle atomically and return its SHA-256, so a build can record what it made."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = pickle.dumps(bundle, protocol=pickle.HIGHEST_PROTOCOL)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(path)
    return hashlib.sha256(payload).hexdigest()


def load_bundle(path: Path) -> SymptomModelBundle:
    with path.open("rb") as handle:
        bundle = pickle.load(handle)
    if not isinstance(bundle, SymptomModelBundle):
        raise TypeError(f"{path} does not hold a symptom model bundle")
    if len(bundle.feature_names) == 0 or len(bundle.labels) == 0:
        raise ValueError(f"{path} holds a bundle with no features or no labels")
    return bundle

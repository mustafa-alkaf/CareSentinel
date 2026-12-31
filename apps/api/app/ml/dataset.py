"""Reading the symptom-disease dataset honestly: its duplicates, its quirks and its fingerprint.

The published dataset repeats the same 304 symptom profiles 4,920 times. Training and testing on
rows drawn from that file puts near-copies on both sides of the split, which is why the baseline
scores 100% and why the number means nothing (docs/baseline-model.md).

Every pipeline here therefore works on *profiles*, not rows: identical symptom patterns are
collapsed to one example before anything is split. Deduplicating first is equivalent to grouping
the split by symptom profile, and leaves nothing to leak.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd  # type: ignore[import-untyped]

TARGET_COLUMN = "prognosis"
TRAINING_FILE = "Training.csv"


@dataclass(frozen=True)
class DatasetFingerprint:
    """Enough to tell whether two runs used the same data."""

    name: str
    sha256: str
    rows: int
    features: int
    classes: int
    profiles: int

    @property
    def version(self) -> str:
        """A short, stable version string derived from the file's contents."""
        return f"profiles-{self.profiles}-{self.sha256[:12]}"

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "sha256": self.sha256,
            "rows": self.rows,
            "features": self.features,
            "classes": self.classes,
            "profiles": self.profiles,
        }


@dataclass(frozen=True)
class SymptomDataset:
    """The deduplicated dataset: one row per distinct symptom profile."""

    features: pd.DataFrame
    targets: np.ndarray
    labels: tuple[str, ...]
    feature_names: tuple[str, ...]
    fingerprint: DatasetFingerprint
    duplicate_rows: int
    conflicting_profiles: tuple[tuple[str, ...], ...]
    dead_features: tuple[str, ...]

    def __len__(self) -> int:
        return len(self.features)

    def label_of(self, target: int) -> str:
        return self.labels[target]

    def summary(self) -> "DatasetSummary":
        counts = np.bincount(self.targets)
        return DatasetSummary(
            fingerprint=self.fingerprint,
            duplicate_rows_removed=self.duplicate_rows,
            conflicting_profiles=len(self.conflicting_profiles),
            dead_features=self.dead_features,
            smallest_class=int(counts.min()),
            largest_class=int(counts.max()),
        )


@dataclass(frozen=True)
class DatasetSummary:
    """What a run should record about the data it used."""

    fingerprint: DatasetFingerprint
    duplicate_rows_removed: int
    conflicting_profiles: int
    dead_features: tuple[str, ...]
    smallest_class: int
    largest_class: int

    @property
    def rows(self) -> int:
        return self.fingerprint.rows

    @property
    def profiles(self) -> int:
        return self.fingerprint.profiles

    @property
    def classes(self) -> int:
        return self.fingerprint.classes

    def as_dict(self) -> dict[str, object]:
        return {
            **self.fingerprint.as_dict(),
            "duplicate_rows_removed": self.duplicate_rows_removed,
            "conflicting_profiles": self.conflicting_profiles,
            "dead_features": list(self.dead_features),
            "examples_per_class": {"min": self.smallest_class, "max": self.largest_class},
        }


def fingerprint_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_raw(data_dir: Path) -> pd.DataFrame:
    """The file as published.

    pandas renames the duplicated `fluid_overload` header to `fluid_overload.1`. Inference maps
    the readable form "fluid overload" to that second column, so the feature names must stay
    exactly as pandas produces them.
    """
    return pd.read_csv(data_dir / TRAINING_FILE, encoding="utf-8-sig")


def load_dataset(data_dir: Path, name: str = "symptom-disease") -> SymptomDataset:
    frame = load_raw(data_dir)
    if TARGET_COLUMN not in frame.columns:
        raise ValueError(f"{TRAINING_FILE} has no {TARGET_COLUMN} column")
    feature_names = tuple(column for column in frame.columns if column != TARGET_COLUMN)
    values = frame[list(feature_names)]
    unexpected = {value for column in feature_names for value in values[column].unique()} - {0, 1}
    if unexpected:
        raise ValueError(f"{TRAINING_FILE} holds non-binary symptom values: {sorted(unexpected)}")

    labels = tuple(sorted(frame[TARGET_COLUMN].unique()))
    index = {label: position for position, label in enumerate(labels)}
    deduplicated = frame.drop_duplicates(subset=list(feature_names) + [TARGET_COLUMN]).reset_index(drop=True)

    # The same symptoms under two diagnoses would be irreducible label noise. The published file
    # has none; a future release might, and silently keeping both copies would hide it.
    profiles = deduplicated[list(feature_names)].apply(lambda row: tuple(row), axis=1)
    conflicting = tuple(
        tuple(sorted(group)) for _, group in deduplicated.groupby(profiles)[TARGET_COLUMN] if len(set(group)) > 1
    )

    features = deduplicated[list(feature_names)].reset_index(drop=True)
    dead = tuple(column for column in feature_names if int(features[column].sum()) == 0)
    return SymptomDataset(
        features=features,
        targets=np.array([index[label] for label in deduplicated[TARGET_COLUMN]], dtype=int),
        labels=labels,
        feature_names=feature_names,
        fingerprint=DatasetFingerprint(
            name=name,
            sha256=fingerprint_file(data_dir / TRAINING_FILE),
            rows=len(frame),
            features=len(feature_names),
            classes=len(labels),
            profiles=len(deduplicated),
        ),
        duplicate_rows=len(frame) - len(deduplicated),
        conflicting_profiles=conflicting,
        dead_features=dead,
    )


def vector_for(symptoms: Sequence[str], feature_names: Sequence[str]) -> np.ndarray:
    """A one-row feature vector in the model's own column order."""
    position = {name: index for index, name in enumerate(feature_names)}
    vector = np.zeros(len(feature_names), dtype=int)
    for symptom in symptoms:
        if symptom in position:
            vector[position[symptom]] = 1
    return vector

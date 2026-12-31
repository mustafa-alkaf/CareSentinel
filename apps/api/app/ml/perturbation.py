"""Perturbing a symptom profile the way a real patient reports one.

The published dataset is separable by construction. Each condition was written from a fixed
symptom template, 80 of the 132 symptoms appear under exactly one condition, and for all 304
distinct profiles the nearest other profile has the same condition. Deduplicating and splitting
by profile removes the copied rows but not that structure, so every reasonable model still
scores 100% and the comparison says nothing (docs/symptom-model.md).

What a model actually faces is a patient who forgets some of the picture and volunteers things
that are not part of it. These perturbations apply exactly that to the *test* side of each fold,
leaving training on the textbook data, and that is where the models separate.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd  # type: ignore[import-untyped]


@dataclass(frozen=True)
class Perturbation:
    """One way of degrading a reported symptom profile."""

    name: str
    description: str
    drop_rate: float = 0.0
    add_count: int = 0
    copies: int = 1

    @property
    def is_identity(self) -> bool:
        return self.drop_rate == 0.0 and self.add_count == 0


CLEAN = Perturbation("clean", "The profile exactly as the dataset records it")

SCENARIOS: tuple[Perturbation, ...] = (
    CLEAN,
    Perturbation(
        "forgets_some",
        "Each reported symptom is forgotten with probability 0.3",
        drop_rate=0.3,
        copies=5,
    ),
    Perturbation(
        "forgets_half",
        "Each reported symptom is forgotten with probability 0.5",
        drop_rate=0.5,
        copies=5,
    ),
    Perturbation(
        "volunteers_extra",
        "Two symptoms that are not part of the picture are reported as well",
        add_count=2,
        copies=5,
    ),
    Perturbation(
        "realistic",
        "Forgets 30% of the picture and volunteers two unrelated symptoms",
        drop_rate=0.3,
        add_count=2,
        copies=5,
    ),
    Perturbation(
        "noisy",
        "Forgets half the picture and volunteers three unrelated symptoms",
        drop_rate=0.5,
        add_count=3,
        copies=5,
    ),
)

# The scenario the model is selected on: the clean task is saturated, so choosing on it would
# pick whichever model happens to come first.
SELECTION_SCENARIO = "realistic"


def apply(
    features: pd.DataFrame,
    targets: np.ndarray,
    perturbation: Perturbation,
    seed: int,
) -> tuple[pd.DataFrame, np.ndarray]:
    """Return perturbed copies of every row, with the targets repeated to match.

    A row never loses its last symptom: a presentation with nothing reported tests the caller's
    handling of empty input, not the model's accuracy, and is left to a separate test.
    """
    if perturbation.is_identity:
        return features, targets
    rng = np.random.default_rng(seed)
    matrix = features.to_numpy(copy=True)
    rows, columns = matrix.shape
    perturbed = np.empty((rows * perturbation.copies, columns), dtype=matrix.dtype)
    for copy in range(perturbation.copies):
        block = matrix.copy()
        for index in range(rows):
            present = np.flatnonzero(block[index])
            if perturbation.drop_rate and len(present) > 1:
                keep = rng.random(len(present)) >= perturbation.drop_rate
                if not keep.any():
                    keep[rng.integers(len(present))] = True  # keep one, chosen uniformly
                block[index, present[~keep]] = 0
            if perturbation.add_count:
                absent = np.flatnonzero(block[index] == 0)
                extra = rng.choice(absent, size=min(perturbation.add_count, len(absent)), replace=False)
                block[index, extra] = 1
        perturbed[copy * rows : (copy + 1) * rows] = block
    return (
        pd.DataFrame(perturbed, columns=features.columns),
        np.tile(targets, perturbation.copies),
    )

"""Metrics for a ranked, probabilistic diagnosis: how often the answer is in the list, how well
the probabilities mean what they say, and what abstaining buys.

Top-1 accuracy alone hides both of the things that matter clinically. A model that puts the right
condition second is far more useful than one that does not list it at all, and a model that is
90% confident when it is right 40% of the time cannot be used to decide when to abstain.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from sklearn.metrics import f1_score  # type: ignore[import-untyped]

CALIBRATION_BINS = 10
ABSTENTION_THRESHOLDS = (0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def ranked(scores: np.ndarray) -> np.ndarray:
    """Class indices per row, most likely first."""
    return np.argsort(-scores, axis=1, kind="stable")


def top_k_accuracy(scores: np.ndarray, targets: np.ndarray, k: int) -> float:
    """How often the true class is among the k highest-scoring ones."""
    if k >= scores.shape[1]:
        return 1.0
    best = ranked(scores)[:, :k]
    return float(np.mean([target in row for row, target in zip(best, targets, strict=True)]))


def expected_calibration_error(probabilities: np.ndarray, targets: np.ndarray, bins: int = CALIBRATION_BINS) -> float:
    """Mean gap between stated confidence and observed accuracy, weighted by bin size.

    Confidence is the probability given to the top-ranked class, which is the number a caller
    would act on when deciding whether to trust the answer.
    """
    confidence = probabilities.max(axis=1)
    correct = probabilities.argmax(axis=1) == targets
    edges = np.linspace(0.0, 1.0, bins + 1)
    error = 0.0
    for lower, upper in zip(edges[:-1], edges[1:], strict=True):
        # The top bin includes 1.0; the others are half-open, so every point lands in one bin.
        inside = (confidence > lower) & (confidence <= upper) if upper < 1.0 else (confidence > lower)
        if not inside.any():
            continue
        error += inside.mean() * abs(correct[inside].mean() - confidence[inside].mean())
    return float(error)


def brier_score(probabilities: np.ndarray, targets: np.ndarray) -> float:
    """Multi-class Brier score: mean squared error against the one-hot truth, 0 is perfect."""
    one_hot = np.zeros_like(probabilities)
    one_hot[np.arange(len(targets)), targets] = 1.0
    return float(np.mean(np.sum((probabilities - one_hot) ** 2, axis=1)))


@dataclass(frozen=True)
class AbstentionPoint:
    threshold: float
    coverage: float
    accuracy: float


def abstention_curve(
    probabilities: np.ndarray,
    targets: np.ndarray,
    thresholds: Sequence[float] = ABSTENTION_THRESHOLDS,
) -> tuple[AbstentionPoint, ...]:
    """Accuracy on the cases a model would answer, for each confidence it would answer above.

    Accuracy is reported on the covered cases only: a model that answers a tenth of the time and
    is right every time has coverage 0.1 and accuracy 1.0, which is the trade-off to look at.
    """
    confidence = probabilities.max(axis=1)
    correct = probabilities.argmax(axis=1) == targets
    points = []
    for threshold in thresholds:
        answered = confidence >= threshold
        coverage = float(answered.mean())
        accuracy = float(correct[answered].mean()) if answered.any() else 0.0
        points.append(AbstentionPoint(float(threshold), coverage, accuracy))
    return tuple(points)


@dataclass(frozen=True)
class ClassificationMetrics:
    top1: float
    top3: float
    top5: float
    macro_f1: float
    expected_calibration_error: float
    brier: float
    abstention: tuple[AbstentionPoint, ...]
    support: int

    def as_dict(self) -> dict[str, object]:
        return {
            "top1": round(self.top1, 4),
            "top3": round(self.top3, 4),
            "top5": round(self.top5, 4),
            "macro_f1": round(self.macro_f1, 4),
            "expected_calibration_error": round(self.expected_calibration_error, 4),
            "brier": round(self.brier, 4),
            "support": self.support,
            "abstention": [
                {
                    "threshold": point.threshold,
                    "coverage": round(point.coverage, 4),
                    "accuracy": round(point.accuracy, 4),
                }
                for point in self.abstention
            ],
        }


def evaluate_predictions(
    probabilities: np.ndarray,
    targets: np.ndarray,
    class_count: int,
    calibrated: bool = True,
) -> ClassificationMetrics:
    """Score one set of predictions.

    `calibrated` says whether the columns are probabilities. For a model that only produces
    decision-function scores, ranking metrics still hold but calibration ones do not, and they
    are reported as not-a-number rather than as a flattering zero.
    """
    predicted = probabilities.argmax(axis=1)
    return ClassificationMetrics(
        top1=top_k_accuracy(probabilities, targets, 1),
        top3=top_k_accuracy(probabilities, targets, 3),
        top5=top_k_accuracy(probabilities, targets, 5),
        macro_f1=float(f1_score(targets, predicted, average="macro", labels=range(class_count), zero_division=0)),
        expected_calibration_error=(expected_calibration_error(probabilities, targets) if calibrated else float("nan")),
        brier=brier_score(probabilities, targets) if calibrated else float("nan"),
        abstention=abstention_curve(probabilities, targets) if calibrated else (),
        support=len(targets),
    )

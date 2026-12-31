"""Retraining the symptom model: compare candidates honestly, calibrate the winner, record both.

The protocol answers two problems with this dataset, in order.

*The copied rows.* 4,920 rows hold only 304 distinct symptom profiles, so a row-level split puts
copies of the same example on both sides and any model scores about 100%. Everything here is
measured over profiles, not rows (app/ml/dataset.py).

*The templates.* Deduplicating is not enough. Each condition was written from a fixed symptom
template, so the profiles within a condition are variations on one picture and the conditions
barely overlap. The clean task stays saturated however it is split. The models are therefore
compared under perturbations that model how patients actually report symptoms — forgetting part
of the picture, volunteering things that are not part of it (app/ml/perturbation.py) — and the
model is selected on the realistic scenario, not the clean one.

The run is reproducible: one seed fixes the folds, the estimators and the perturbations.
"""

import logging
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd  # type: ignore[import-untyped]
import sklearn  # type: ignore[import-untyped]
from sklearn.calibration import CalibratedClassifierCV  # type: ignore[import-untyped]
from sklearn.ensemble import RandomForestClassifier  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold  # type: ignore[import-untyped]
from sklearn.naive_bayes import BernoulliNB  # type: ignore[import-untyped]
from sklearn.svm import SVC  # type: ignore[import-untyped]
from sklearn.tree import DecisionTreeClassifier  # type: ignore[import-untyped]

from app.ml.bundle import SymptomModelBundle
from app.ml.dataset import DatasetSummary, SymptomDataset, load_dataset
from app.ml.metrics import ClassificationMetrics, evaluate_predictions
from app.ml.perturbation import CLEAN, SCENARIOS, SELECTION_SCENARIO, Perturbation
from app.ml.perturbation import apply as perturb
from app.ml.training import SPLIT_SEED, TEST_SIZE, train_baseline

logger = logging.getLogger(__name__)

SEED = SPLIT_SEED  # the baseline's seed, so one number reproduces both pipelines
CV_FOLDS = 5  # the rarest condition has five profiles: one lands in each fold
CV_REPEATS = 5
CALIBRATION_FOLDS = 3


@dataclass(frozen=True)
class ModelCandidate:
    name: str
    description: str
    build: Callable[[], Any]
    produces_probabilities: bool


def candidates() -> tuple[ModelCandidate, ...]:
    """The models compared, simplest first so a tie is broken towards the simpler one."""
    return (
        ModelCandidate(
            "bernoulli_nb",
            "Bernoulli naive Bayes, the natural fit for binary symptom indicators",
            lambda: BernoulliNB(alpha=1.0),
            True,
        ),
        ModelCandidate(
            "decision_tree",
            "A single decision tree: the interpretable floor",
            lambda: DecisionTreeClassifier(random_state=SEED),
            True,
        ),
        ModelCandidate(
            "logistic_regression",
            "Multinomial logistic regression with L2 regularisation",
            lambda: LogisticRegression(C=1.0, max_iter=2000, random_state=SEED),
            True,
        ),
        ModelCandidate(
            "linear_svc",
            "Linear support vector classifier: the published baseline's family",
            lambda: SVC(kernel="linear", random_state=SEED),
            False,
        ),
        ModelCandidate(
            "random_forest",
            "Random forest of 500 trees",
            lambda: RandomForestClassifier(n_estimators=500, random_state=SEED, n_jobs=-1),
            True,
        ),
    )


def scores_of(estimator: Any, features: pd.DataFrame) -> np.ndarray:
    """Class scores, as probabilities when the estimator has them and margins when it does not."""
    if hasattr(estimator, "predict_proba"):
        return np.asarray(estimator.predict_proba(features))
    return np.asarray(estimator.decision_function(features))


def _fit(build: Callable[[], Any], features: pd.DataFrame, targets: np.ndarray) -> Any:
    estimator = build()
    with warnings.catch_warnings():
        # scikit-learn 1.5 passes `iprint` to SciPy's L-BFGS-B, which no longer accepts it. The
        # warning says nothing about the fit and would otherwise drown the run's own output.
        warnings.filterwarnings("ignore", message="Unknown solver options: iprint")
        estimator.fit(features, targets)
    return estimator


@dataclass(frozen=True)
class ScenarioResult:
    """One candidate's cross-validated metrics under one perturbation."""

    scenario: str
    folds: int
    calibrated: bool
    top1: tuple[float, float]
    top3: tuple[float, float]
    top5: tuple[float, float]
    macro_f1: tuple[float, float]
    expected_calibration_error: tuple[float, float]
    brier: tuple[float, float]

    def as_dict(self) -> dict[str, object]:
        def pair(value: tuple[float, float]) -> dict[str, float] | None:
            if np.isnan(value[0]):
                return None
            return {"mean": round(value[0], 4), "std": round(value[1], 4)}

        return {
            "scenario": self.scenario,
            "folds": self.folds,
            "calibrated": self.calibrated,
            "top1": pair(self.top1),
            "top3": pair(self.top3),
            "top5": pair(self.top5),
            "macro_f1": pair(self.macro_f1),
            "expected_calibration_error": pair(self.expected_calibration_error),
            "brier": pair(self.brier),
        }


@dataclass(frozen=True)
class CandidateResult:
    name: str
    description: str
    calibrated: bool
    scenarios: Mapping[str, ScenarioResult]

    def scenario(self, name: str) -> ScenarioResult:
        return self.scenarios[name]

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "calibrated": self.calibrated,
            "scenarios": {name: result.as_dict() for name, result in self.scenarios.items()},
        }


def _aggregate(scenario: str, folds: list[ClassificationMetrics], calibrated: bool) -> ScenarioResult:
    def pair(getter: Callable[[ClassificationMetrics], float]) -> tuple[float, float]:
        values = np.array([getter(fold) for fold in folds], dtype=float)
        if np.isnan(values).all():
            return (float("nan"), float("nan"))
        return (float(np.mean(values)), float(np.std(values)))

    return ScenarioResult(
        scenario=scenario,
        folds=len(folds),
        calibrated=calibrated,
        top1=pair(lambda fold: fold.top1),
        top3=pair(lambda fold: fold.top3),
        top5=pair(lambda fold: fold.top5),
        macro_f1=pair(lambda fold: fold.macro_f1),
        expected_calibration_error=pair(lambda fold: fold.expected_calibration_error),
        brier=pair(lambda fold: fold.brier),
    )


def cross_validate(
    dataset: SymptomDataset,
    build: Callable[[], Any],
    *,
    produces_probabilities: bool,
    folds: int = CV_FOLDS,
    repeats: int = CV_REPEATS,
    scenarios: Sequence[Perturbation] = SCENARIOS,
) -> dict[str, ScenarioResult]:
    """Cross-validate the estimator, scoring every scenario from the same fitted model per fold.

    Training is always on the unperturbed profiles. Only the held-out side is degraded, which is
    the question being asked: a model learned from textbook descriptions, meeting real reporting.
    """
    splitter = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=SEED)
    collected: dict[str, list[ClassificationMetrics]] = {scenario.name: [] for scenario in scenarios}
    for fold, (train_index, test_index) in enumerate(splitter.split(dataset.features, dataset.targets)):
        estimator = _fit(build, dataset.features.iloc[train_index], dataset.targets[train_index])
        held_out = dataset.features.iloc[test_index].reset_index(drop=True)
        held_out_targets = dataset.targets[test_index]
        for scenario in scenarios:
            features, targets = perturb(held_out, held_out_targets, scenario, seed=SEED + fold)
            collected[scenario.name].append(
                evaluate_predictions(
                    scores_of(estimator, features),
                    targets,
                    class_count=len(dataset.labels),
                    calibrated=produces_probabilities,
                )
            )
    return {name: _aggregate(name, metrics, produces_probabilities) for name, metrics in collected.items() if metrics}


def calibration_builders(build: Callable[[], Any], dataset: SymptomDataset) -> dict[str, Callable[[], Any]]:
    """The estimator as it is, and wrapped in each calibration method, for comparison.

    Whether calibration helps is a question about the data, not a given. With five to ten
    examples per condition it can easily make the probabilities worse, and the run says which
    happened instead of assuming.
    """
    smallest = int(np.bincount(dataset.targets).min())
    # The inner split happens on a fold's training part, which holds (folds - 1) / folds of each
    # class; the wrapper needs at least one example per class per inner fold.
    available = max(2, int(smallest * (CV_FOLDS - 1) / CV_FOLDS))
    inner = min(CALIBRATION_FOLDS, available)

    def wrap(method: str) -> Callable[[], Any]:
        return lambda: CalibratedClassifierCV(build(), method=method, cv=StratifiedKFold(n_splits=inner))

    return {"none": build, "sigmoid": wrap("sigmoid"), "isotonic": wrap("isotonic")}


def select_calibration(
    results: Mapping[str, Mapping[str, ScenarioResult]],
    *,
    scenario: str = SELECTION_SCENARIO,
) -> str:
    """The calibration method with the best Brier score under the selection scenario.

    Candidates are compared on discrimination — does the right condition come top — and the
    calibration method on the Brier score, which is a strictly proper scoring rule: it is
    minimised only by stating probabilities that are true, so it charges for a wrong answer and
    for a confidence that does not hold up, in one number. The pipeline's output is a ranked list
    with probabilities and an abstention threshold, so how good those probabilities are is part
    of the product rather than a nicety; and selecting on top-1 alone is the habit this phase
    exists to correct. The report prints both, so a reader can disagree with the choice.

    A method whose score cannot be measured — an estimator with no probabilities at all — is
    never chosen here; `train_symptom_model` falls back to one that can produce them.
    """

    def key(item: tuple[str, Mapping[str, ScenarioResult]]) -> tuple[float, float]:
        metrics = item[1][scenario]
        unusable = float("inf")
        return (
            metrics.brier[0] if not np.isnan(metrics.brier[0]) else unusable,
            metrics.expected_calibration_error[0] if not np.isnan(metrics.expected_calibration_error[0]) else unusable,
        )

    return min(results.items(), key=key)[0]


@dataclass(frozen=True)
class BaselineComparison:
    """The published recipe, measured the usual way and then honestly."""

    published_row_split_accuracy: float
    profile_scenarios: Mapping[str, ScenarioResult]

    def as_dict(self) -> dict[str, object]:
        return {
            "published_row_split_accuracy": round(self.published_row_split_accuracy, 4),
            "note": (
                "The published 70/30 split is taken over rows, and the 4,920 rows hold only 304 "
                "distinct symptom profiles, so the test set is almost entirely made of profiles the "
                "model has already seen. Measured over distinct profiles the score is unchanged, "
                "because the conditions are separable by construction; it falls only once the "
                "reported symptoms are degraded."
            ),
            "profile_scenarios": {name: result.as_dict() for name, result in self.profile_scenarios.items()},
        }


@dataclass(frozen=True)
class TrainingReport:
    dataset: DatasetSummary
    protocol: dict[str, object]
    comparison: tuple[CandidateResult, ...]
    selected: str
    calibration: str
    calibration_comparison: Mapping[str, Mapping[str, ScenarioResult]]
    baseline: BaselineComparison
    model: dict[str, object]
    trained_at: str

    @property
    def final(self) -> Mapping[str, ScenarioResult]:
        """The scenarios of the model that was actually saved."""
        return self.calibration_comparison[self.calibration]

    def as_dict(self) -> dict[str, object]:
        return {
            "trained_at": self.trained_at,
            "dataset": self.dataset.as_dict(),
            "protocol": self.protocol,
            "comparison": [result.as_dict() for result in self.comparison],
            "selected": self.selected,
            "calibration": self.calibration,
            "calibration_comparison": {
                method: {name: result.as_dict() for name, result in scenarios.items()}
                for method, scenarios in self.calibration_comparison.items()
            },
            "baseline": self.baseline.as_dict(),
            "model": self.model,
        }

    def calibration_table(self) -> str:
        """Calibration error and Brier score per method, under each scenario."""
        names = [scenario.name for scenario in SCENARIOS if scenario.name in self.final]
        header = f"{'calibration':<14}{'metric':<8}" + "".join(f"{name:>18}" for name in names)
        lines = [header, "-" * len(header)]
        for method, scenarios in self.calibration_comparison.items():
            for label, getter in (
                ("top-1", lambda result: result.top1),
                ("top-3", lambda result: result.top3),
                ("ECE", lambda result: result.expected_calibration_error),
                ("Brier", lambda result: result.brier),
            ):
                cells = []
                for name in names:
                    value = getter(scenarios[name])
                    cells.append("—".rjust(18) if np.isnan(value[0]) else f"{value[0]:>18.3f}")
                marker = " *" if method == self.calibration else ""
                lines.append(f"{method + marker:<14}{label:<8}" + "".join(cells))
        return "\n".join(lines)

    def table(self, metric: str = "top1") -> str:
        """The comparison as a text table, one row per candidate and one column per scenario."""
        names = [scenario.name for scenario in SCENARIOS if scenario.name in self.comparison[0].scenarios]
        header = f"{'model':<22}" + "".join(f"{name:>18}" for name in names)
        lines = [header, "-" * len(header)]
        for candidate in self.comparison:
            cells = []
            for name in names:
                value = getattr(candidate.scenarios[name], metric)
                cells.append("—".rjust(18) if np.isnan(value[0]) else f"{value[0]:>11.3f} ±{value[1]:<5.3f}")
            lines.append(f"{candidate.name:<22}" + "".join(cells))
        return "\n".join(lines)


def select(results: Sequence[CandidateResult], scenario: str = SELECTION_SCENARIO) -> CandidateResult:
    """The best candidate under the selection scenario, on top-1 then top-3.

    Ties keep the earlier, simpler candidate, which is why the list is ordered simplest first.
    """
    return max(results, key=lambda result: (result.scenario(scenario).top1[0], result.scenario(scenario).top3[0]))


def train_symptom_model(
    data_dir: Path,
    *,
    folds: int = CV_FOLDS,
    repeats: int = CV_REPEATS,
    only: Sequence[str] | None = None,
    scenarios: Sequence[Perturbation] = SCENARIOS,
) -> tuple[SymptomModelBundle, TrainingReport]:
    """Run the whole protocol and return the fitted bundle with the report that justifies it."""
    dataset = load_dataset(data_dir)
    chosen = [candidate for candidate in candidates() if only is None or candidate.name in only]
    if not chosen:
        raise ValueError(f"No candidate matches {list(only or [])}")
    if all(scenario.name != SELECTION_SCENARIO for scenario in scenarios):
        raise ValueError(f"The scenarios must include {SELECTION_SCENARIO!r}, which selects the model")

    comparison = []
    for candidate in chosen:
        logger.info("cross_validating", extra={"candidate": candidate.name})
        comparison.append(
            CandidateResult(
                name=candidate.name,
                description=candidate.description,
                calibrated=candidate.produces_probabilities,
                scenarios=cross_validate(
                    dataset,
                    candidate.build,
                    produces_probabilities=candidate.produces_probabilities,
                    folds=folds,
                    repeats=repeats,
                    scenarios=scenarios,
                ),
            )
        )

    winner = select(comparison)
    build = next(candidate.build for candidate in chosen if candidate.name == winner.name)
    produces_probabilities = next(
        candidate.produces_probabilities for candidate in chosen if candidate.name == winner.name
    )
    builders = calibration_builders(build, dataset)
    calibration_results: dict[str, Mapping[str, ScenarioResult]] = {}
    for method, builder in builders.items():
        logger.info("calibrating", extra={"candidate": winner.name, "method": method})
        calibration_results[method] = cross_validate(
            dataset,
            builder,
            # Only a wrapped estimator is guaranteed to give probabilities; unwrapped it depends
            # on the candidate, and without them the calibration metrics are not defined.
            produces_probabilities=produces_probabilities or method != "none",
            folds=folds,
            repeats=repeats,
            scenarios=scenarios,
        )
    method = select_calibration(calibration_results, scenario=SELECTION_SCENARIO)
    if method == "none" and not produces_probabilities:
        # The saved model has to give probabilities for a ranked, abstainable answer.
        method = "sigmoid"
    calibrate = builders[method]

    # The published recipe, both ways: on its own row-level split, and under this protocol.
    published = train_baseline(data_dir)
    svc = next((result for result in comparison if result.name == "linear_svc"), None)
    baseline = BaselineComparison(
        published_row_split_accuracy=published.held_out_accuracy,
        profile_scenarios=svc.scenarios
        if svc is not None
        else cross_validate(
            dataset,
            lambda: SVC(kernel="linear", random_state=SEED),
            produces_probabilities=False,
            folds=folds,
            repeats=repeats,
            scenarios=scenarios,
        ),
    )

    estimator = _fit(calibrate, dataset.features, dataset.targets)
    suffix = "" if method == "none" else f"+{method}"
    bundle = SymptomModelBundle(
        estimator=estimator,
        feature_names=dataset.feature_names,
        labels=dataset.labels,
        model_name=f"{winner.name}{suffix}",
        model_version=f"{winner.name}-{method}-{dataset.fingerprint.sha256[:8]}-s{SEED}",
        dataset_version=dataset.fingerprint.version,
        dataset_sha256=dataset.fingerprint.sha256,
        sklearn_version=sklearn.__version__,
        calibration=method,
        metrics={name: result.as_dict() for name, result in calibration_results[method].items()},
    )
    report = TrainingReport(
        dataset=dataset.summary(),
        protocol={
            "split": "repeated stratified k-fold over distinct symptom profiles",
            "folds": folds,
            "repeats": repeats,
            "seed": SEED,
            "training_data": "unperturbed profiles; only the held-out side is degraded",
            "selection": f"top-1 under the {SELECTION_SCENARIO!r} scenario, because the clean task is saturated",
            "calibration": (
                "none, sigmoid and isotonic are measured on the selected model; the one with the "
                f"best Brier score under the {SELECTION_SCENARIO!r} scenario is used"
            ),
            "scenarios": {scenario.name: scenario.description for scenario in scenarios},
            "published_baseline_split": f"{int((1 - TEST_SIZE) * 100)}/{int(TEST_SIZE * 100)} over rows, seed {SEED}",
        },
        comparison=tuple(comparison),
        selected=winner.name,
        calibration=method,
        calibration_comparison=calibration_results,
        baseline=baseline,
        model=bundle.describe(),
        trained_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    return bundle, report


__all__ = [
    "CLEAN",
    "CV_FOLDS",
    "CV_REPEATS",
    "SEED",
    "BaselineComparison",
    "CandidateResult",
    "ModelCandidate",
    "ScenarioResult",
    "TrainingReport",
    "calibration_builders",
    "candidates",
    "cross_validate",
    "scores_of",
    "select",
    "select_calibration",
    "train_symptom_model",
]

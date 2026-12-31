"""The retraining pipeline: the dataset's duplicates, the metrics, the perturbations, the run."""

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.ml import metrics, perturbation
from app.ml.bundle import MINIMUM_PROBABILITY, SymptomModelBundle, load_bundle, save_bundle
from app.ml.dataset import load_dataset, load_raw, vector_for
from app.ml.pipeline import (
    CandidateResult,
    ScenarioResult,
    candidates,
    select_calibration,
    train_symptom_model,
)
from app.ml.pipeline import select as select_candidate
from app.ml.registry import register
from app.models.governance import DatasetVersion, ModelVersion

FAST = {"only": ["bernoulli_nb", "logistic_regression"], "repeats": 1}


@pytest.fixture(scope="module")
def dataset():
    return load_dataset(get_settings().SYMPTOM_DATA_DIR)


@pytest.fixture(scope="module")
def trained():
    return train_symptom_model(get_settings().SYMPTOM_DATA_DIR, **FAST)


# --- The dataset ------------------------------------------------------------------------


def test_the_published_rows_collapse_to_a_few_hundred_distinct_profiles(dataset):
    raw = load_raw(get_settings().SYMPTOM_DATA_DIR)
    assert len(raw) == 4920 and dataset.fingerprint.rows == 4920
    assert len(dataset) == 304 and dataset.duplicate_rows == 4920 - 304
    assert len(dataset.labels) == 41 and len(dataset.feature_names) == 132
    # The duplicated `fluid_overload` header: pandas renames the second, inference relies on it.
    assert "fluid_overload" in dataset.feature_names and "fluid_overload.1" in dataset.feature_names


def test_a_column_that_is_always_zero_is_reported_rather_than_dropped(dataset):
    """Dropping it would change the feature order the baseline and inference both depend on."""
    assert dataset.dead_features == ("fluid_overload",)
    assert "fluid_overload" in dataset.feature_names


def test_no_symptom_profile_carries_two_diagnoses(dataset):
    assert dataset.conflicting_profiles == ()


def test_the_fingerprint_identifies_the_file_and_the_profiles(dataset):
    again = load_dataset(get_settings().SYMPTOM_DATA_DIR)
    assert dataset.fingerprint == again.fingerprint
    assert dataset.fingerprint.version == f"profiles-304-{dataset.fingerprint.sha256[:12]}"


def test_a_non_binary_symptom_value_is_refused(tmp_path):
    frame = pd.DataFrame({"cough": [0, 2], "fever": [1, 0], "prognosis": ["a", "b"]})
    frame.to_csv(tmp_path / "Training.csv", index=False)
    with pytest.raises(ValueError, match="non-binary"):
        load_dataset(tmp_path)


def test_a_profile_under_two_diagnoses_is_reported(tmp_path):
    frame = pd.DataFrame(
        {"cough": [1, 1, 0], "fever": [1, 1, 1], "prognosis": ["flu", "covid", "flu"]},
    )
    frame.to_csv(tmp_path / "Training.csv", index=False)
    loaded = load_dataset(tmp_path)
    assert loaded.conflicting_profiles == (("covid", "flu"),)


def test_a_vector_follows_the_model_column_order_and_ignores_unknown_names():
    assert list(vector_for(["b", "unknown"], ["a", "b", "c"])) == [0, 1, 0]


# --- Metrics ----------------------------------------------------------------------------


def test_top_k_accuracy_counts_the_true_class_anywhere_in_the_first_k():
    scores = np.array([[0.1, 0.7, 0.2], [0.6, 0.3, 0.1]])
    targets = np.array([2, 0])
    assert metrics.top_k_accuracy(scores, targets, 1) == 0.5
    assert metrics.top_k_accuracy(scores, targets, 2) == 1.0
    assert metrics.top_k_accuracy(scores, targets, 5) == 1.0  # k beyond the classes is everything


def test_calibration_error_is_zero_when_confidence_matches_accuracy():
    # Ten cases at 0.8 confidence, right eight times: perfectly calibrated at that confidence.
    probabilities = np.tile(np.array([0.8, 0.2]), (10, 1))
    targets = np.array([0] * 8 + [1] * 2)
    assert metrics.expected_calibration_error(probabilities, targets) == pytest.approx(0.0, abs=1e-9)


def test_calibration_error_grows_with_overconfidence():
    probabilities = np.tile(np.array([1.0, 0.0]), (10, 1))
    targets = np.array([0] * 5 + [1] * 5)
    assert metrics.expected_calibration_error(probabilities, targets) == pytest.approx(0.5)


def test_brier_is_zero_for_a_perfect_forecast_and_two_for_a_confident_mistake():
    certain = np.array([[1.0, 0.0]])
    assert metrics.brier_score(certain, np.array([0])) == pytest.approx(0.0)
    assert metrics.brier_score(certain, np.array([1])) == pytest.approx(2.0)


def test_abstention_trades_coverage_for_accuracy():
    probabilities = np.array([[0.95, 0.05], [0.55, 0.45], [0.51, 0.49]])
    targets = np.array([0, 1, 1])  # only the confident one is right
    points = {point.threshold: point for point in metrics.abstention_curve(probabilities, targets, (0.0, 0.9))}
    assert points[0.0].coverage == 1.0 and points[0.0].accuracy == pytest.approx(1 / 3)
    assert points[0.9].coverage == pytest.approx(1 / 3) and points[0.9].accuracy == 1.0


def test_metrics_report_calibration_as_undefined_for_a_model_without_probabilities():
    scores = np.array([[2.0, -1.0], [-0.5, 0.5]])
    result = metrics.evaluate_predictions(scores, np.array([0, 1]), class_count=2, calibrated=False)
    assert result.top1 == 1.0
    assert np.isnan(result.expected_calibration_error) and np.isnan(result.brier)
    assert result.abstention == ()


# --- Perturbations ----------------------------------------------------------------------


def _frame(rows: list[list[int]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=[f"s{index}" for index in range(len(rows[0]))])


def test_the_clean_scenario_changes_nothing():
    features = _frame([[1, 0, 1, 0]])
    targets = np.array([0])
    result, result_targets = perturbation.apply(features, targets, perturbation.CLEAN, seed=1)
    assert result is features and result_targets is targets


def test_forgetting_never_removes_the_last_symptom():
    features = _frame([[1, 0, 0, 0]] * 20)
    everything = perturbation.Perturbation("all", "d", drop_rate=1.0, copies=3)
    result, targets = perturbation.apply(features, np.zeros(20, dtype=int), everything, seed=7)
    assert len(result) == 60 and len(targets) == 60
    assert (result.to_numpy().sum(axis=1) == 1).all()


def test_volunteering_extra_symptoms_adds_exactly_that_many():
    features = _frame([[1, 0, 0, 0, 0]] * 10)
    extra = perturbation.Perturbation("extra", "d", add_count=2)
    result, _ = perturbation.apply(features, np.zeros(10, dtype=int), extra, seed=3)
    assert (result.to_numpy().sum(axis=1) == 3).all()


def test_perturbations_are_reproducible_from_the_seed():
    features = _frame([[1, 1, 1, 0, 0]] * 8)
    targets = np.zeros(8, dtype=int)
    scenario = perturbation.Perturbation("mixed", "d", drop_rate=0.5, add_count=1, copies=2)
    first, _ = perturbation.apply(features, targets, scenario, seed=11)
    again, _ = perturbation.apply(features, targets, scenario, seed=11)
    other, _ = perturbation.apply(features, targets, scenario, seed=12)
    assert first.equals(again) and not first.equals(other)


def test_the_selection_scenario_is_one_of_the_shipped_scenarios():
    assert perturbation.SELECTION_SCENARIO in {scenario.name for scenario in perturbation.SCENARIOS}


# --- Selection --------------------------------------------------------------------------


def _scenario(name: str, top1: float, top3: float = 0.0, ece: float = 0.0, brier: float = 0.0) -> ScenarioResult:
    return ScenarioResult(
        scenario=name,
        folds=5,
        calibrated=True,
        top1=(top1, 0.0),
        top3=(top3, 0.0),
        top5=(top3, 0.0),
        macro_f1=(top1, 0.0),
        expected_calibration_error=(ece, 0.0),
        brier=(brier, 0.0),
    )


def test_a_candidate_is_chosen_on_the_realistic_scenario_not_the_saturated_one():
    scenario = perturbation.SELECTION_SCENARIO
    saturated = CandidateResult(
        "saturated", "d", True, {"clean": _scenario("clean", 1.0), scenario: _scenario(scenario, 0.60)}
    )
    robust = CandidateResult(
        "robust", "d", True, {"clean": _scenario("clean", 0.98), scenario: _scenario(scenario, 0.90)}
    )
    assert select_candidate([saturated, robust]).name == "robust"


def test_a_tie_keeps_the_earlier_simpler_candidate():
    scenario = perturbation.SELECTION_SCENARIO
    first = CandidateResult("simple", "d", True, {scenario: _scenario(scenario, 0.9, top3=0.95)})
    second = CandidateResult("complex", "d", True, {scenario: _scenario(scenario, 0.9, top3=0.95)})
    assert select_candidate([first, second]).name == "simple"


def test_calibration_is_chosen_on_the_brier_score():
    scenario = perturbation.SELECTION_SCENARIO
    results = {
        "none": {scenario: _scenario(scenario, 0.94, ece=0.51, brier=0.40)},
        "sigmoid": {scenario: _scenario(scenario, 0.92, ece=0.59, brier=0.50)},
        "isotonic": {scenario: _scenario(scenario, 0.86, ece=0.05, brier=0.22)},
    }
    assert select_calibration(results, scenario=scenario) == "isotonic"


def test_a_method_whose_probabilities_cannot_be_scored_is_never_chosen():
    scenario = perturbation.SELECTION_SCENARIO
    results = {
        "none": {scenario: _scenario(scenario, 0.99, ece=float("nan"), brier=float("nan"))},
        "sigmoid": {scenario: _scenario(scenario, 0.80, ece=0.20, brier=0.40)},
    }
    assert select_calibration(results, scenario=scenario) == "sigmoid"


# --- The run ----------------------------------------------------------------------------


def test_training_compares_every_requested_candidate_under_every_scenario(trained):
    _, report = trained
    assert [result.name for result in report.comparison] == FAST["only"]
    expected = {scenario.name for scenario in perturbation.SCENARIOS}
    for result in report.comparison:
        assert set(result.scenarios) == expected
    assert set(report.calibration_comparison) == {"none", "sigmoid", "isotonic"}
    assert report.calibration in report.calibration_comparison
    assert report.protocol["seed"] == 20 and report.protocol["folds"] == 5


def test_the_clean_task_is_saturated_and_degraded_reporting_is_not(trained):
    """The finding the whole protocol exists for: a clean split cannot separate these models."""
    _, report = trained
    for result in report.comparison:
        assert result.scenario("clean").top1[0] > 0.95
        assert result.scenario("noisy").top1[0] < result.scenario("clean").top1[0]
        assert result.scenario("forgets_half").top1[0] < result.scenario("forgets_some").top1[0]


def test_the_published_baseline_is_reported_both_ways(trained):
    _, report = trained
    assert report.baseline.published_row_split_accuracy == pytest.approx(1.0)
    assert report.baseline.profile_scenarios["clean"].top1[0] == pytest.approx(1.0)
    assert report.baseline.profile_scenarios[perturbation.SELECTION_SCENARIO].top1[0] < 1.0


def test_the_report_tables_name_every_candidate_and_scenario(trained):
    _, report = trained
    table = report.table("top1")
    assert all(result.name in table for result in report.comparison)
    assert "realistic" in table and "clean" in table
    calibration = report.calibration_table()
    assert "Brier" in calibration and "*" in calibration


def test_the_report_serialises_to_plain_json(trained):
    import json

    _, report = trained
    document = json.loads(json.dumps(report.as_dict()))
    assert document["selected"] in FAST["only"]
    assert document["dataset"]["profiles"] == 304


def test_the_trained_bundle_carries_its_own_data_and_ranks_conditions(trained):
    bundle, report = trained
    assert bundle.labels and bundle.feature_names
    assert bundle.dataset_sha256 == report.dataset.fingerprint.sha256
    assert bundle.model_version.endswith("-s20")
    top = bundle.top(["chest_pain", "breathlessness", "sweating", "vomiting"], 5)
    assert top and top[0].rank == 1
    assert [candidate.rank for candidate in top] == list(range(1, len(top) + 1))
    assert all(candidate.probability >= MINIMUM_PROBABILITY for candidate in top)
    assert sorted(top, key=lambda c: -c.probability) == list(top)


def test_an_unknown_symptom_alone_still_produces_a_ranked_answer(trained):
    """Resolving names is the caller's job; the model must not raise on a vector of zeros."""
    bundle, _ = trained
    assert bundle.top(["not-a-symptom"], 3) is not None


def test_training_refuses_a_candidate_name_it_does_not_have():
    with pytest.raises(ValueError, match="No candidate matches"):
        train_symptom_model(get_settings().SYMPTOM_DATA_DIR, only=["nonsense"])


def test_training_refuses_to_run_without_the_scenario_that_selects_the_model():
    with pytest.raises(ValueError, match="must include"):
        train_symptom_model(get_settings().SYMPTOM_DATA_DIR, only=["bernoulli_nb"], scenarios=[perturbation.CLEAN])


def test_every_candidate_is_described_and_named_once():
    names = [candidate.name for candidate in candidates()]
    assert len(names) == len(set(names))
    for candidate in candidates():
        assert candidate.description and candidate.build() is not None


# --- The artifact -----------------------------------------------------------------------


def test_a_bundle_survives_the_round_trip_to_disk(trained, tmp_path):
    bundle, _ = trained
    path = tmp_path / "model.pkl"
    digest = save_bundle(bundle, path)
    assert len(digest) == 64 and not path.with_suffix(".pkl.tmp").exists()
    loaded = load_bundle(path)
    assert loaded.describe() == bundle.describe()
    symptoms = ["itching", "skin_rash", "nodal_skin_eruptions"]
    assert loaded.top(symptoms, 3) == bundle.top(symptoms, 3)


def test_loading_something_that_is_not_a_bundle_is_refused(tmp_path):
    import pickle

    path = tmp_path / "wrong.pkl"
    path.write_bytes(pickle.dumps({"not": "a bundle"}))
    with pytest.raises(TypeError, match="does not hold a symptom model bundle"):
        load_bundle(path)


def test_an_empty_bundle_is_refused(tmp_path):
    import pickle

    path = tmp_path / "empty.pkl"
    path.write_bytes(
        pickle.dumps(
            SymptomModelBundle(
                estimator=None,
                feature_names=(),
                labels=(),
                model_name="x",
                model_version="x",
                dataset_version="x",
                dataset_sha256="x",
                sklearn_version="x",
                calibration="none",
            )
        )
    )
    with pytest.raises(ValueError, match="no features or no labels"):
        load_bundle(path)


# --- The registry -----------------------------------------------------------------------


def test_registering_a_run_records_the_data_and_the_model(db_session, trained, tmp_path):
    bundle, report = trained
    registration = register(db_session, bundle, report, tmp_path / "model.pkl", "a" * 64)
    assert registration.created_dataset and registration.created_model

    dataset_row = db_session.get(DatasetVersion, registration.dataset_version_id)
    assert dataset_row.checksum == bundle.dataset_sha256 and dataset_row.record_count == 304
    assert dataset_row.metadata_json["duplicate_rows_removed"] == 4616

    model_row = db_session.get(ModelVersion, registration.model_version_id)
    assert model_row.algorithm == report.selected and model_row.is_active
    assert model_row.sklearn_version == bundle.sklearn_version
    assert model_row.feature_order_json == list(bundle.feature_names)
    assert model_row.metrics_json["artifact_sha256"] == "a" * 64
    assert model_row.metrics_json["protocol"]["seed"] == 20
    assert model_row.dataset_version_id == dataset_row.id


def test_registering_the_same_run_again_updates_it_rather_than_duplicating(db_session, trained, tmp_path):
    bundle, report = trained
    first = register(db_session, bundle, report, tmp_path / "a.pkl", "a" * 64)
    second = register(db_session, bundle, report, tmp_path / "b.pkl", "b" * 64)
    assert second.dataset_version_id == first.dataset_version_id
    assert second.model_version_id == first.model_version_id
    assert not second.created_dataset and not second.created_model
    assert db_session.get(ModelVersion, second.model_version_id).artifact_path.endswith("b.pkl")


def test_activating_a_model_stands_down_the_previous_one(db_session, trained, tmp_path):
    bundle, report = trained
    register(db_session, bundle, report, tmp_path / "a.pkl", "a" * 64)
    newer = SymptomModelBundle(**{**bundle.__dict__, "model_version": bundle.model_version + "-next"})
    registration = register(db_session, newer, report, tmp_path / "b.pkl", "b" * 64)
    active = db_session.scalars(select(ModelVersion).where(ModelVersion.is_active)).all()
    assert [model.id for model in active] == [registration.model_version_id]

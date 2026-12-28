"""Symptom normalization and baseline inference regression tests."""

import numpy as np

from app.core.config import get_settings
from app.ml.inference import aliases_for, infer
from app.ml.normalization import match_symptoms, normalize


def test_normalization_variants_and_duplicates():
    aliases = {"skin rash": "skin_rash", "fluid overload": "fluid_overload.1"}
    result = match_symptoms([" Skin_Rash, skin   rash ", "fluid_overload", "unknown"], aliases)
    assert result.recognized == ["skin_rash", "fluid_overload.1"]
    assert result.duplicates == ["skin   rash"]
    assert result.unknown == ["unknown"]


def test_fluid_overload_maps_to_the_deduplicated_feature():
    assert aliases_for(["fluid_overload", "fluid_overload.1"])["fluid overload"] == "fluid_overload.1"


def test_vertigo_spacing_normalization():
    assert normalize("(vertigo) Paroymsal  Positional Vertigo") == normalize("(vertigo) Paroymsal Positional Vertigo")


def test_inference_preserves_raw_label_without_probability():
    output = infer(["vomiting", "indigestion", "loss of appetite", "abdominal pain"])
    assert output.raw_label == "Peptic ulcer diseae"
    assert not hasattr(output, "probability")


def test_baseline_training_is_reproducible_and_covers_the_dataset():
    from app.ml.training import train_baseline

    data_dir = get_settings().SYMPTOM_DATA_DIR
    first, second = train_baseline(data_dir), train_baseline(data_dir)
    assert len(first.model.classes_) == 41
    assert first.model.n_features_in_ == 132
    assert "fluid_overload.1" in first.model.feature_names_in_
    assert (first.training_rows, first.held_out_rows) == (3444, 1476)
    assert np.array_equal(first.model.coef_, second.model.coef_)


def test_reference_predictions_match_the_committed_cases():
    import json
    from pathlib import Path

    cases = json.loads((Path(__file__).parent / "fixtures" / "baseline_prediction_cases.json").read_text())
    for case in cases:
        assert infer(case["symptoms"]).raw_label == case["raw_label"], case["name"]

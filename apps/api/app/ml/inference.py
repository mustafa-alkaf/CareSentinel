"""Single-label baseline SVC inference service."""

from dataclasses import dataclass
from time import perf_counter

import numpy as np
import pandas as pd  # type: ignore[import-untyped]

from app.ml.artifacts import disease_labels, load_model
from app.ml.exceptions import ModelMetadataError, NoRecognizedSymptomsError
from app.ml.normalization import MatchResult, match_symptoms, normalize


@dataclass(frozen=True)
class InferenceOutput:
    raw_label: str
    matches: MatchResult
    input_feature_count: int
    duration_ms: float
    model_version: str = "baseline-svc-1"
    dataset_version: str = "symptom-csv-1"


def aliases_for(features: list[str]) -> dict[str, str]:
    aliases = {}
    for feature in features:
        aliases[normalize(feature.replace(".1", ""))] = feature
    return aliases


def infer(values: list[str]) -> InferenceOutput:
    model = load_model()
    features = [str(x) for x in model.feature_names_in_]
    if len(features) != int(model.n_features_in_):
        raise ModelMetadataError("Model feature metadata mismatch")
    matches = match_symptoms(values, aliases_for(features))
    if not matches.recognized:
        raise NoRecognizedSymptomsError("At least one supported symptom is required")
    vector = np.zeros(len(features), dtype=int)
    index = {name: i for i, name in enumerate(features)}
    for feature in matches.recognized:
        vector[index[feature]] = 1
    started = perf_counter()
    prediction = int(model.predict(pd.DataFrame([vector], columns=features))[0])
    duration = (perf_counter() - started) * 1000
    labels = disease_labels()
    if prediction < 0 or prediction >= len(labels):
        raise ModelMetadataError("Predicted class is not registered")
    return InferenceOutput(labels[prediction], matches, int(vector.sum()), duration)

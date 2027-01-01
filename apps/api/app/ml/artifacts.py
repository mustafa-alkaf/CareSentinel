"""Cached loading of trusted repository model artifacts."""

import csv
import pickle
from functools import lru_cache
from typing import Any

from app.core.config import get_settings
from app.ml.exceptions import ModelMetadataError, ModelUnavailableError


@lru_cache
def load_model() -> Any:
    try:
        with get_settings().BASELINE_MODEL_PATH.open("rb") as handle:
            model = pickle.load(handle)
    except Exception as exc:
        raise ModelUnavailableError("Trusted model could not be loaded") from exc
    if not hasattr(model, "feature_names_in_") or not hasattr(model, "classes_"):
        raise ModelMetadataError("Model metadata is incomplete")
    return model


@lru_cache
def disease_labels() -> list[str]:
    with (get_settings().SYMPTOM_DATA_DIR / "Training.csv").open(encoding="utf-8-sig") as handle:
        return sorted({row["prognosis"] for row in csv.DictReader(handle)})


@lru_cache
def symptom_columns() -> tuple[str, ...]:
    """The dataset's symptom column names, read from the header alone.

    The whole training file is a few hundred kilobytes and `load_dataset` validates every cell of
    it; anything that only needs to know *which* symptoms exist — the symptom interview reading a
    complaint, for one — should not pay for that.
    """
    with (get_settings().SYMPTOM_DATA_DIR / "Training.csv").open(encoding="utf-8-sig") as handle:
        header = next(csv.reader(handle), [])
    return tuple(column.strip() for column in header if column.strip() and column.strip() != "prognosis")

"""Recording a training run in the model registry.

A result nobody can trace back to its data and its code is not a result. Every run writes the
dataset it used, with its checksum, and the model it produced, with its metrics, its artifact
path and the scikit-learn version that fitted it. Re-running with the same data and seed updates
the same two rows instead of piling up copies.
"""

import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.bundle import SymptomModelBundle
from app.ml.pipeline import TrainingReport
from app.models.governance import DatasetVersion, ModelVersion

DATASET_SOURCE = (
    "Public symptom-disease dataset in data/symptom-disease, deduplicated to one row per distinct "
    "symptom profile before any split."
)


@dataclass(frozen=True)
class Registration:
    dataset_version_id: uuid.UUID
    model_version_id: uuid.UUID
    created_dataset: bool
    created_model: bool


def register(
    db: Session,
    bundle: SymptomModelBundle,
    report: TrainingReport,
    artifact_path: Path,
    artifact_sha256: str,
    *,
    activate: bool = True,
) -> Registration:
    """Write (or refresh) the dataset and model rows for this run and return their identifiers."""
    dataset = db.scalar(
        select(DatasetVersion).where(
            DatasetVersion.name == "symptom-disease",
            DatasetVersion.version == bundle.dataset_version,
        )
    )
    created_dataset = dataset is None
    if dataset is None:
        dataset = DatasetVersion(
            name="symptom-disease",
            version=bundle.dataset_version,
            source=DATASET_SOURCE,
        )
        db.add(dataset)
    dataset.checksum = bundle.dataset_sha256
    dataset.record_count = report.dataset.profiles
    dataset.metadata_json = report.dataset.as_dict()
    dataset.is_active = True
    db.flush()

    model = db.scalar(
        select(ModelVersion).where(ModelVersion.name == bundle.model_name, ModelVersion.version == bundle.model_version)
    )
    created_model = model is None
    if model is None:
        model = ModelVersion(name=bundle.model_name, version=bundle.model_version, algorithm=report.selected)
        db.add(model)
    model.algorithm = report.selected
    model.artifact_path = str(artifact_path)
    model.sklearn_version = bundle.sklearn_version
    model.dataset_version_id = dataset.id
    model.feature_order_json = list(bundle.feature_names)
    model.metrics_json = {
        "artifact_sha256": artifact_sha256,
        "protocol": report.protocol,
        "calibration": report.calibration,
        "scenarios": {name: result.as_dict() for name, result in report.final.items()},
        "calibration_comparison": {
            method: {name: result.as_dict() for name, result in scenarios.items()}
            for method, scenarios in report.calibration_comparison.items()
        },
        "baseline": report.baseline.as_dict(),
        "trained_at": report.trained_at,
    }
    model.is_active = activate
    if activate:
        # Exactly one active model at a time: an inference log that names a version is only
        # meaningful if "the model in use" is unambiguous.
        db.flush()
        for other in db.scalars(select(ModelVersion).where(ModelVersion.id != model.id, ModelVersion.is_active)):
            other.is_active = False
    db.flush()
    return Registration(dataset.id, model.id, created_dataset, created_model)

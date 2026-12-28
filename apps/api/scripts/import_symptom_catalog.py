"""Idempotently import the symptom-disease CSV catalogue into the knowledge tables."""

from __future__ import annotations

import ast
import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.clinical_knowledge import (
    Condition,
    ConditionAlias,
    ConditionMedication,
    ConditionPrecaution,
    ConditionSymptom,
    DietRecommendation,
    MedicationKnowledge,
    ReviewStatus,
    Symptom,
    WorkoutRecommendation,
)

CONDITION_ALIASES = {"peptic ulcer diseae": "Peptic ulcer disease"}


class ImportValidationError(ValueError):
    """Raised after malformed dataset rows have been collected and reported."""

    def __init__(self, errors: list[str]):
        super().__init__("Symptom catalogue import validation failed:\n" + "\n".join(errors))
        self.errors = errors


@dataclass
class ImportSummary:
    created: dict[str, int] = field(default_factory=dict)
    updated: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)

    def bump(self, action: str, entity: str) -> None:
        target = getattr(self, action)
        target[entity] = target.get(entity, 0) + 1

    def format(self) -> str:
        return "\n".join(
            f"{action}: " + ", ".join(f"{key}={value}" for key, value in sorted(values.items()))
            for action, values in (("created", self.created), ("updated", self.updated), ("skipped", self.skipped))
        )


def normalize_name(value: str) -> str:
    """Normalize dataset underscores and whitespace to one searchable form."""
    value = value.strip().lower().replace("_", " ")
    return re.sub(r"\s+", " ", value)


def stable_code(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", normalize_name(value)).strip("_")


def canonical_condition_name(value: str) -> str:
    return CONDITION_ALIASES.get(normalize_name(value), value.strip())


def _rows(path: Path, required: set[str], errors: list[str]) -> list[dict[str, str]]:
    if not path.exists():
        errors.append(f"{path.name}: file is missing")
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = set(reader.fieldnames or [])
        missing = required - headers
        if missing:
            errors.append(f"{path.name}: missing required column(s): {', '.join(sorted(missing))}")
            return []
        return [dict(row) for row in reader]


def _list_cell(value: str, location: str, errors: list[str]) -> list[str]:
    if not value.strip():
        return []
    try:
        parsed = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        errors.append(f"{location}: expected a Python-style list")
        return []
    if not isinstance(parsed, list) or any(not isinstance(item, str) for item in parsed):
        errors.append(f"{location}: expected a list of text values")
        return []
    return list(dict.fromkeys(item.strip() for item in parsed if item.strip()))


def _get_or_create_condition(session: Session, name: str, summary: ImportSummary) -> Condition:
    canonical = canonical_condition_name(name)
    normalized = normalize_name(canonical)
    condition = session.scalar(select(Condition).where(Condition.normalized_name == normalized))
    if condition is None:
        condition = Condition(
            code=stable_code(canonical),
            name=canonical,
            normalized_name=normalized,
            review_status=ReviewStatus.DRAFT,
            is_active=True,
        )
        session.add(condition)
        session.flush()
        summary.bump("created", "conditions")
    else:
        summary.bump("skipped", "conditions")
    return condition


def import_symptom_catalog_data(session: Session, data_dir: Path | None = None) -> ImportSummary:
    """Import all supported dataset knowledge files in one caller-owned transaction."""
    data_dir = data_dir or get_settings().SYMPTOM_DATA_DIR
    errors: list[str] = []
    summary = ImportSummary()
    severity_rows = _rows(data_dir / "Symptom-severity.csv", {"Symptom", "weight"}, errors)
    symptom_rows = _rows(
        data_dir / "symtoms_df.csv",
        {"Disease", "Symptom_1", "Symptom_2", "Symptom_3", "Symptom_4"},
        errors,
    )
    description_rows = _rows(data_dir / "description.csv", {"Disease", "Description"}, errors)
    precaution_rows = _rows(
        data_dir / "precautions_df.csv",
        {"Disease", "Precaution_1", "Precaution_2", "Precaution_3", "Precaution_4"},
        errors,
    )
    medication_rows = _rows(data_dir / "medications.csv", {"Disease", "Medication"}, errors)
    diet_rows = _rows(data_dir / "diets.csv", {"Disease", "Diet"}, errors)
    workout_rows = _rows(data_dir / "workout_df.csv", {"disease", "workout"}, errors)
    if errors:
        raise ImportValidationError(errors)

    weights: dict[str, float] = {}
    known_symptoms = {item.normalized_name: item for item in session.scalars(select(Symptom)).all()}
    for line, row in enumerate(severity_rows, start=2):
        name = row["Symptom"].strip()
        try:
            weight = float(row["weight"])
        except ValueError:
            errors.append(f"Symptom-severity.csv:{line}: weight must be numeric")
            continue
        if not name:
            errors.append(f"Symptom-severity.csv:{line}: Symptom is empty")
            continue
        normalized = normalize_name(name)
        weights[normalized] = weight
        symptom = known_symptoms.get(normalized)
        if symptom is None:
            symptom = Symptom(
                code=stable_code(name),
                name=normalized,
                normalized_name=normalized,
                aliases=[name],
                is_active=True,
            )
            session.add(symptom)
            known_symptoms[normalized] = symptom
            summary.bump("created", "symptoms")
        else:
            if name not in symptom.aliases:
                symptom.aliases = [*symptom.aliases, name]
                summary.bump("updated", "symptom_aliases")
            summary.bump("skipped", "symptoms")
    session.flush()

    for line, row in enumerate(description_rows, start=2):
        disease, text = row["Disease"].strip(), row["Description"].strip()
        if not disease or not text:
            errors.append(f"description.csv:{line}: Disease and Description are required")
            continue
        condition = _get_or_create_condition(session, disease, summary)
        if condition.description != text:
            condition.description = text
            summary.bump("updated", "condition_descriptions")
        else:
            summary.bump("skipped", "condition_descriptions")

    # Ensure diseases present only in secondary files are still represented.
    for rows, key in (
        (symptom_rows, "Disease"),
        (precaution_rows, "Disease"),
        (medication_rows, "Disease"),
        (diet_rows, "Disease"),
        (workout_rows, "disease"),
    ):
        for row in rows:
            if row[key].strip():
                _get_or_create_condition(session, row[key], summary)
    session.flush()
    conditions = {item.normalized_name: item for item in session.scalars(select(Condition)).all()}
    symptoms = {item.normalized_name: item for item in session.scalars(select(Symptom)).all()}
    condition_symptom_keys = {
        (item.condition_id, item.symptom_id) for item in session.scalars(select(ConditionSymptom)).all()
    }

    for line, row in enumerate(symptom_rows, start=2):
        disease = normalize_name(canonical_condition_name(row["Disease"]))
        if not disease:
            errors.append(f"symtoms_df.csv:{line}: Disease is empty")
            continue
        for column in ("Symptom_1", "Symptom_2", "Symptom_3", "Symptom_4"):
            raw = row[column].strip()
            if not raw:
                continue
            normalized = normalize_name(raw)
            symptom = symptoms.get(normalized)
            if symptom is None:
                symptom = Symptom(
                    code=stable_code(raw), name=normalized, normalized_name=normalized, aliases=[raw], is_active=True
                )
                session.add(symptom)
                session.flush()
                symptoms[normalized] = symptom
                summary.bump("created", "symptoms")
            association_key = (conditions[disease].id, symptom.id)
            if association_key not in condition_symptom_keys:
                session.add(
                    ConditionSymptom(
                        condition_id=conditions[disease].id,
                        symptom_id=symptom.id,
                        weight=weights.get(normalized),
                        is_common=True,
                        is_red_flag=False,
                    )
                )
                condition_symptom_keys.add(association_key)
                summary.bump("created", "condition_symptoms")
            else:
                summary.bump("skipped", "condition_symptoms")

    def replace_ordered(model: Any, condition: Condition, values: list[str], entity: str) -> None:
        unique = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        for position, value in enumerate(unique, start=1):
            existing = session.scalar(
                select(model).where(model.condition_id == condition.id, model.position == position)
            )
            attr = "instruction" if model is ConditionPrecaution else "recommendation"
            if existing is None:
                session.add(model(condition_id=condition.id, position=position, **{attr: value}))
                summary.bump("created", entity)
            elif getattr(existing, attr) != value:
                setattr(existing, attr, value)
                summary.bump("updated", entity)
            else:
                summary.bump("skipped", entity)

    for row in precaution_rows:
        condition = conditions[normalize_name(canonical_condition_name(row["Disease"]))]
        replace_ordered(
            condition=condition,
            model=ConditionPrecaution,
            entity="precautions",
            values=[row[f"Precaution_{i}"] for i in range(1, 5)],
        )
    for line, row in enumerate(diet_rows, start=2):
        replace_ordered(
            DietRecommendation,
            conditions[normalize_name(canonical_condition_name(row["Disease"]))],
            _list_cell(row["Diet"], f"diets.csv:{line}", errors),
            "diets",
        )

    workout_by_condition: dict[str, list[str]] = {}
    for line, row in enumerate(workout_rows, start=2):
        if not row["disease"].strip() or not row["workout"].strip():
            errors.append(f"workout_df.csv:{line}: disease and workout are required")
            continue
        key = normalize_name(canonical_condition_name(row["disease"]))
        workout_by_condition.setdefault(key, []).append(row["workout"])
    for normalized, values in workout_by_condition.items():
        replace_ordered(WorkoutRecommendation, conditions[normalized], values, "workouts")

    medications_by_name = {item.normalized_name: item for item in session.scalars(select(MedicationKnowledge)).all()}
    condition_medication_keys = {
        (item.condition_id, item.medication_id, item.relationship_type)
        for item in session.scalars(select(ConditionMedication)).all()
    }
    for line, row in enumerate(medication_rows, start=2):
        condition = conditions[normalize_name(canonical_condition_name(row["Disease"]))]
        for name in _list_cell(row["Medication"], f"medications.csv:{line}", errors):
            normalized = normalize_name(name)
            medication = medications_by_name.get(normalized)
            if medication is None:
                medication = MedicationKnowledge(name=name, normalized_name=normalized, is_active=True)
                session.add(medication)
                session.flush()
                medications_by_name[normalized] = medication
                summary.bump("created", "medications")
            else:
                summary.bump("skipped", "medications")
            relationship_key = (condition.id, medication.id, "dataset_reference")
            if relationship_key not in condition_medication_keys:
                session.add(
                    ConditionMedication(
                        condition_id=condition.id, medication_id=medication.id, relationship_type="dataset_reference"
                    )
                )
                condition_medication_keys.add(relationship_key)
                summary.bump("created", "condition_medications")
            else:
                summary.bump("skipped", "condition_medications")

    canonical = conditions.get(normalize_name("Peptic ulcer disease"))
    if canonical is not None:
        alias = session.scalar(select(ConditionAlias).where(ConditionAlias.normalized_alias == "peptic ulcer diseae"))
        if alias is None:
            session.add(
                ConditionAlias(
                    condition_id=canonical.id,
                    alias="Peptic ulcer diseae",
                    normalized_alias="peptic ulcer diseae",
                    source="Training.csv; symtoms_df.csv; precautions_df.csv",
                    reason="Confirmed dataset spelling error; recommendation datasets use the canonical spelling.",
                    is_active=True,
                )
            )
            summary.bump("created", "condition_aliases")
        else:
            summary.bump("skipped", "condition_aliases")

    if errors:
        raise ImportValidationError(errors)
    session.flush()
    return summary


def main() -> None:
    with SessionLocal() as session:
        try:
            summary = import_symptom_catalog_data(session)
            session.commit()
        except Exception:
            session.rollback()
            raise
    print("Symptom catalogue import complete")
    print(summary.format())


if __name__ == "__main__":
    main()

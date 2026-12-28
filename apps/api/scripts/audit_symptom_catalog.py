"""Read-only consistency audit for the symptom-disease CSV dataset."""

import argparse
import csv
import difflib
import json
from collections import Counter, defaultdict
from pathlib import Path

from app.core.config import get_settings
from scripts.import_symptom_catalog import normalize_name

SOURCES = {
    "training": ("Training.csv", "prognosis"),
    "symptoms": ("symtoms_df.csv", "Disease"),
    "descriptions": ("description.csv", "Disease"),
    "precautions": ("precautions_df.csv", "Disease"),
    "medications": ("medications.csv", "Disease"),
    "diets": ("diets.csv", "Disease"),
    "workouts": ("workout_df.csv", "disease"),
}


def values(path: Path, column: str) -> list[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [row[column].strip() for row in csv.DictReader(handle) if row.get(column, "").strip()]


def build_report(data_dir: Path | None = None) -> dict[str, object]:
    data_dir = data_dir or get_settings().SYMPTOM_DATA_DIR
    by_source = {name: values(data_dir / filename, column) for name, (filename, column) in SOURCES.items()}
    unique = {name: sorted(set(items)) for name, items in by_source.items()}
    model = set(unique["training"])
    recommendations = set().union(*(set(unique[key]) for key in SOURCES if key != "training"))
    normalized: dict[str, set[str]] = defaultdict(set)
    for items in unique.values():
        for item in items:
            normalized[normalize_name(item)].add(item)
    all_names = sorted(set().union(*(set(items) for items in unique.values())))
    likely = []
    for index, left in enumerate(all_names):
        for right in all_names[index + 1 :]:
            if (
                normalize_name(left) != normalize_name(right)
                and difflib.SequenceMatcher(None, left.lower(), right.lower()).ratio() >= 0.92
            ):
                likely.append([left, right])
    symptom_values = values(data_dir / "Symptom-severity.csv", "Symptom")
    symptom_counts = Counter(normalize_name(item) for item in symptom_values)
    return {
        "counts_by_source": {
            name: {"rows": len(rows), "unique_conditions": len(set(rows))} for name, rows in by_source.items()
        },
        "dataset_conditions_absent_from_model": sorted(recommendations - model),
        "model_classes_absent_from_recommendations": sorted(model - recommendations),
        "case_only_differences": [
            sorted(names) for names in normalized.values() if len(names) > 1 and len({n.lower() for n in names}) == 1
        ],
        "underscore_space_differences": [
            sorted(names) for names in normalized.values() if len(names) > 1 and any("_" in n for n in names)
        ],
        "likely_typographical_variants": likely,
        "duplicate_normalized_conditions": [sorted(names) for names in normalized.values() if len(names) > 1],
        "duplicate_normalized_symptoms": sorted(name for name, count in symptom_counts.items() if count > 1),
        "missing_descriptions": sorted(recommendations - set(unique["descriptions"])),
        "missing_precautions": sorted(recommendations - set(unique["precautions"])),
        "missing_medications": sorted(recommendations - set(unique["medications"])),
        "missing_diets": sorted(recommendations - set(unique["diets"])),
        "missing_workouts": sorted(recommendations - set(unique["workouts"])),
        "orphaned_links": [],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args()
    report = build_report()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    for section, result in report.items():
        print(f"\n{section.replace('_', ' ').title()}")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

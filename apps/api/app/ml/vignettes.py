"""The clinical vignettes in data/vignettes/vignettes.yaml, and the presentations they describe.

Every symptom a vignette names has to exist in at least one of the two vocabularies the systems
read — the red-flag ruleset's, or the public dataset's columns — or that part of the case is
silently invisible to every system and the benchmark quietly becomes easier. Validation refuses
such a vignette rather than letting it through.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings
from app.models.assessment import UrgencyLevel
from app.services.triage_rules import Presentation, Ruleset, get_ruleset

MONTHS_IN_A_YEAR = 12


class VignetteError(ValueError):
    pass


@dataclass(frozen=True)
class Vignette:
    id: str
    title: str
    narrative: str
    reference_level: UrgencyLevel
    rationale: str
    source: str | None
    age_years: float | None
    symptoms: tuple[str, ...]
    denied: tuple[str, ...]
    facts: Mapping[str, bool]
    observations: Mapping[str, float]
    expected_conditions: tuple[str, ...]

    def presentation(self) -> Presentation:
        """What the systems are given: age as a measurement, symptoms open-world.

        The history is never treated as complete. A vignette is a paragraph, not a systematic
        review of symptoms, so a symptom it does not mention is unknown unless it is denied.
        """
        observations = dict(self.observations)
        if self.age_years is not None:
            observations.setdefault("age_years", self.age_years)
            observations.setdefault("age_months", self.age_years * MONTHS_IN_A_YEAR)
        return Presentation(
            symptoms=frozenset(self.symptoms),
            denied=frozenset(self.denied),
            observations=observations,
            facts=dict(self.facts),
            history_is_complete=False,
        )


@dataclass(frozen=True)
class VignetteSet:
    version: str
    notice: str
    vignettes: tuple[Vignette, ...]
    # Symptoms a vignette names that only the dataset knows, and vice versa: useful context when
    # one system sees part of a case and another sees the rest.
    rules_only: tuple[str, ...] = field(default_factory=tuple)
    dataset_only: tuple[str, ...] = field(default_factory=tuple)

    def __len__(self) -> int:
        return len(self.vignettes)

    def by_level(self) -> dict[UrgencyLevel, int]:
        counts = dict.fromkeys(UrgencyLevel, 0)
        for vignette in self.vignettes:
            counts[vignette.reference_level] += 1
        return counts

    def get(self, identifier: str) -> Vignette:
        for vignette in self.vignettes:
            if vignette.id == identifier:
                return vignette
        raise KeyError(identifier)


def _text(entry: Mapping[str, Any], key: str, where: str, problems: list[str]) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{where}: {key} must be a non-empty string")
        return ""
    return " ".join(value.split())


def _names(entry: Mapping[str, Any], key: str, where: str, problems: list[str]) -> tuple[str, ...]:
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        problems.append(f"{where}: {key} must be a list of names")
        return ()
    if len(set(value)) != len(value):
        problems.append(f"{where}: {key} names something twice")
    return tuple(value)


def parse_vignettes(
    document: Any,
    *,
    ruleset: Ruleset,
    dataset_columns: Sequence[str],
    known_conditions: Sequence[str] | None = None,
) -> VignetteSet:
    problems: list[str] = []
    if not isinstance(document, dict):
        raise VignetteError("The vignette set must be a mapping")
    entries = document.get("vignettes")
    if not isinstance(entries, list) or not entries:
        raise VignetteError("vignettes must be a non-empty list")

    rule_symptoms = set(ruleset.symptoms)
    columns = set(dataset_columns)
    conditions = set(known_conditions) if known_conditions is not None else None
    vignettes: list[Vignette] = []
    seen: set[str] = set()
    rules_only: set[str] = set()
    dataset_only: set[str] = set()

    for index, entry in enumerate(entries):
        where = f"vignettes[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        identifier = _text(entry, "id", where, problems)
        where = f"vignette {identifier or index}"
        if identifier in seen:
            problems.append(f"{where}: id is used twice")
        seen.add(identifier)

        level = next((item for item in UrgencyLevel if item.value == entry.get("reference_level")), None)
        if level is None:
            allowed = [item.value for item in UrgencyLevel]
            problems.append(f"{where}: reference_level must be one of {allowed}, got {entry.get('reference_level')!r}")

        symptoms = _names(entry, "symptoms", where, problems)
        denied = _names(entry, "denied", where, problems)
        for symptom in (*symptoms, *denied):
            in_rules, in_dataset = symptom in rule_symptoms, symptom in columns
            if not in_rules and not in_dataset:
                problems.append(f"{where}: {symptom!r} is in neither the rule vocabulary nor the dataset columns")
            elif in_rules and not in_dataset:
                rules_only.add(symptom)
            elif in_dataset and not in_rules:
                dataset_only.add(symptom)
        if overlap := set(symptoms) & set(denied):
            problems.append(f"{where}: {sorted(overlap)} are both present and denied")

        facts = entry.get("facts", {})
        if not isinstance(facts, dict) or not all(isinstance(value, bool) for value in facts.values()):
            problems.append(f"{where}: facts must map names to true or false")
            facts = {}
        for name in facts:
            if name not in ruleset.facts:
                problems.append(f"{where}: {name!r} is not a fact the rules know")

        observations = entry.get("observations", {})
        if not isinstance(observations, dict):
            problems.append(f"{where}: observations must map names to numbers")
            observations = {}
        numeric: dict[str, float] = {}
        for name, value in observations.items():
            spec = ruleset.observations.get(name)
            if spec is None:
                problems.append(f"{where}: {name!r} is not a measurement the rules know")
            elif isinstance(value, bool) or not isinstance(value, int | float):
                problems.append(f"{where}: {name} must be a number, got {value!r}")
            elif not spec.accepts(float(value)):
                problems.append(f"{where}: {name} of {value} is outside its plausible range")
            else:
                numeric[name] = float(value)

        expected = _names(entry, "expected_conditions", where, problems)
        if conditions is not None:
            for label in expected:
                if label not in conditions:
                    problems.append(f"{where}: {label!r} is not one of the dataset's class labels")

        age = entry.get("age_years")
        if age is not None and (isinstance(age, bool) or not isinstance(age, int | float) or age < 0):
            problems.append(f"{where}: age_years must be a non-negative number")
            age = None

        if level is None or not identifier:
            continue
        vignettes.append(
            Vignette(
                id=identifier,
                title=_text(entry, "title", where, problems),
                narrative=_text(entry, "narrative", where, problems),
                reference_level=level,
                rationale=_text(entry, "rationale", where, problems),
                source=entry.get("source"),
                age_years=float(age) if age is not None else None,
                symptoms=symptoms,
                denied=denied,
                facts=dict(facts),
                observations=numeric,
                expected_conditions=expected,
            )
        )

    version = _text(document, "version", "vignette set", problems)
    notice = _text(document, "notice", "vignette set", problems)
    if problems:
        raise VignetteError("Invalid vignette set:\n- " + "\n- ".join(problems))
    return VignetteSet(
        version=version,
        notice=notice,
        vignettes=tuple(vignettes),
        rules_only=tuple(sorted(rules_only)),
        dataset_only=tuple(sorted(dataset_only)),
    )


def load_vignettes(
    path: Path,
    *,
    ruleset: Ruleset | None = None,
    dataset_columns: Sequence[str] | None = None,
    known_conditions: Sequence[str] | None = None,
) -> VignetteSet:
    if dataset_columns is None:
        from app.ml.dataset import load_dataset

        dataset = load_dataset(get_settings().SYMPTOM_DATA_DIR)
        dataset_columns = dataset.feature_names
        known_conditions = known_conditions if known_conditions is not None else dataset.labels
    with path.open(encoding="utf-8") as handle:
        return parse_vignettes(
            yaml.safe_load(handle),
            ruleset=ruleset or get_ruleset(),
            dataset_columns=dataset_columns,
            known_conditions=known_conditions,
        )


@lru_cache
def get_vignettes() -> VignetteSet:
    return load_vignettes(get_settings().VIGNETTES_PATH)

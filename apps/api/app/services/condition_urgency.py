"""How soon someone with each condition should be seen: data/triage/condition-urgency.yaml.

A classifier trained on the public symptom-disease dataset returns a condition and never an
urgency, so without this mapping it cannot be compared with a triage system at all. The file is
validated when it is loaded, like the red-flag rules.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings
from app.models.assessment import UrgencyLevel


class ConditionUrgencyError(ValueError):
    pass


@dataclass(frozen=True)
class ConditionUrgency:
    label: str
    urgency: UrgencyLevel
    note: str


@dataclass(frozen=True)
class UrgencyMap:
    version: str
    notice: str
    conditions: Mapping[str, ConditionUrgency]

    def urgency_of(self, label: str) -> UrgencyLevel | None:
        entry = self.conditions.get(label)
        return entry.urgency if entry else None

    def __len__(self) -> int:
        return len(self.conditions)


def parse_urgency_map(document: Any) -> UrgencyMap:
    problems: list[str] = []
    if not isinstance(document, dict):
        raise ConditionUrgencyError("The urgency map must be a mapping")
    entries = document.get("conditions")
    if not isinstance(entries, list) or not entries:
        raise ConditionUrgencyError("conditions must be a non-empty list")

    conditions: dict[str, ConditionUrgency] = {}
    for index, entry in enumerate(entries):
        where = f"conditions[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        label = entry.get("label")
        if not isinstance(label, str) or not label:
            problems.append(f"{where}: label must be a non-empty string")
            continue
        # The labels are the dataset's own class names, trailing spaces included, so they are
        # never trimmed: trimming would stop them matching the model's classes.
        urgency = next((level for level in UrgencyLevel if level.value == entry.get("urgency")), None)
        if urgency is None:
            allowed = [level.value for level in UrgencyLevel]
            problems.append(f"{where}: urgency must be one of {allowed}, got {entry.get('urgency')!r}")
            continue
        note = entry.get("note")
        if not isinstance(note, str) or not note.strip():
            problems.append(f"{where}: note must say why, in a sentence")
            continue
        if label in conditions:
            problems.append(f"{where}: {label!r} is listed twice")
            continue
        conditions[label] = ConditionUrgency(label, urgency, " ".join(note.split()))

    version = document.get("version")
    notice = document.get("notice")
    for name, value in (("version", version), ("notice", notice)):
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{name} must be a non-empty string")
    if problems:
        raise ConditionUrgencyError("Invalid condition urgency map:\n- " + "\n- ".join(problems))
    assert isinstance(version, str) and isinstance(notice, str)
    return UrgencyMap(version=version, notice=" ".join(notice.split()), conditions=conditions)


def load_urgency_map(path: Path) -> UrgencyMap:
    with path.open(encoding="utf-8") as handle:
        return parse_urgency_map(yaml.safe_load(handle))


@lru_cache
def get_urgency_map() -> UrgencyMap:
    return load_urgency_map(get_settings().CONDITION_URGENCY_PATH)

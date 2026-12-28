"""Deterministic symptom normalization and conservative suggestions."""

import difflib
import re
from dataclasses import dataclass


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold().replace("_", " ").replace("-", " "))


@dataclass(frozen=True)
class MatchResult:
    recognized: list[str]
    unknown: list[str]
    duplicates: list[str]
    suggestions: dict[str, str]


def match_symptoms(values: list[str], aliases: dict[str, str]) -> MatchResult:
    recognized: list[str] = []
    unknown: list[str] = []
    duplicates = []
    seen = set()
    for raw in values:
        for item in raw.split(","):
            item = item.strip()
            if not item:
                continue
            key = normalize(item)
            feature = aliases.get(key)
            identity = feature or key
            if identity in seen:
                duplicates.append(item)
                continue
            seen.add(identity)
            (recognized if feature else unknown).append(feature or item)
    suggestions = {}
    keys = list(aliases)
    for raw in unknown:
        found = difflib.get_close_matches(normalize(raw), keys, n=1, cutoff=0.78)
        if found:
            suggestions[raw] = found[0]
    return MatchResult(recognized, unknown, duplicates, suggestions)

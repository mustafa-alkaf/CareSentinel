"""The laboratory catalogue in data/labs/catalogue.json: panels, analytes and reference ranges.

Validated on load, so a broken range stops the API rather than silently mis-flagging results.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.models.labs import ResultFlag


class LabCatalogueError(ValueError):
    pass


@dataclass(frozen=True)
class ReferenceRange:
    low: float | None
    high: float | None
    sex: str | None = None
    min_age: int | None = None

    def matches(self, sex: str | None, age_years: int | None) -> bool:
        if self.sex is not None and self.sex != sex:
            return False
        return not (self.min_age is not None and (age_years is None or age_years < self.min_age))

    @property
    def specificity(self) -> int:
        return (1 if self.sex else 0) + (1 if self.min_age is not None else 0)

    def describe(self, decimals: int) -> str:
        low = f"{self.low:.{decimals}f}" if self.low is not None else None
        high = f"{self.high:.{decimals}f}" if self.high is not None else None
        if low is not None and high is not None:
            return f"{low}–{high}"
        return f"≤ {high}" if high is not None else f"≥ {low}"


@dataclass(frozen=True)
class Analyte:
    code: str
    name: str
    unit: str
    decimals: int
    ranges: tuple[ReferenceRange, ...]
    critical_low: float | None
    critical_high: float | None
    note: str | None

    def range_for(self, sex: str | None, age_years: int | None) -> ReferenceRange:
        candidates = [r for r in self.ranges if r.matches(sex, age_years)]
        if not candidates:
            return self.ranges[0]
        return max(candidates, key=lambda r: r.specificity)

    def flag(self, value: float, sex: str | None, age_years: int | None) -> tuple[ResultFlag, ReferenceRange]:
        reference = self.range_for(sex, age_years)
        if self.critical_low is not None and value <= self.critical_low:
            return ResultFlag.CRITICAL_LOW, reference
        if self.critical_high is not None and value >= self.critical_high:
            return ResultFlag.CRITICAL_HIGH, reference
        if reference.low is not None and value < reference.low:
            return ResultFlag.LOW, reference
        if reference.high is not None and value > reference.high:
            return ResultFlag.HIGH, reference
        return ResultFlag.NORMAL, reference


@dataclass(frozen=True)
class Panel:
    code: str
    name: str
    specimen: str
    analytes: tuple[Analyte, ...]

    def analyte(self, code: str) -> Analyte:
        try:
            return next(a for a in self.analytes if a.code == code)
        except StopIteration:
            raise LabCatalogueError(f"'{code}' is not part of {self.name}") from None


@dataclass(frozen=True)
class LabCatalogue:
    version: str
    notice: str
    panels: dict[str, Panel]

    def panel(self, code: str) -> Panel:
        try:
            return self.panels[code]
        except KeyError:
            raise LabCatalogueError(f"'{code}' is not a laboratory panel") from None

    def search(self, query: str, limit: int = 20) -> list[Panel]:
        text = query.strip().lower()
        if not text:
            return list(self.panels.values())[:limit]
        starts = [p for p in self.panels.values() if p.name.lower().startswith(text) or p.code.startswith(text)]
        contains = [
            p
            for p in self.panels.values()
            if p not in starts and (text in p.name.lower() or any(text in a.name.lower() for a in p.analytes))
        ]
        return (starts + contains)[:limit]


def _ranges(item: dict[str, Any], where: str, problems: list[str]) -> tuple[ReferenceRange, ...]:
    ranges = []
    for raw in item.get("ranges", []):
        low, high = raw.get("low"), raw.get("high")
        if low is None and high is None:
            problems.append(f"{where}: a reference range needs a low or a high value")
        elif low is not None and high is not None and low >= high:
            problems.append(f"{where}: reference range {low}–{high} is not ascending")
        ranges.append(ReferenceRange(low=low, high=high, sex=raw.get("sex"), min_age=raw.get("min_age")))
    if not ranges:
        problems.append(f"{where}: needs at least one reference range")
    if any(r.sex for r in ranges) and not any(r.sex is None for r in ranges):
        problems.append(f"{where}: sex-specific ranges need a fallback range for an unrecorded sex")
    for raw in ranges:
        if raw.sex not in (None, "male", "female"):
            problems.append(f"{where}: unknown sex {raw.sex!r}")
    return tuple(ranges)


def parse_catalogue(document: dict[str, Any]) -> LabCatalogue:
    problems: list[str] = []
    panels: dict[str, Panel] = {}
    for raw_panel in document.get("panels", []):
        code = raw_panel["code"]
        if code in panels:
            problems.append(f"panel {code}: defined twice")
        analytes: list[Analyte] = []
        seen: set[str] = set()
        for raw in raw_panel.get("analytes", []):
            where = f"analyte {code}.{raw['code']}"
            if raw["code"] in seen:
                problems.append(f"{where}: defined twice")
            seen.add(raw["code"])
            if "unit" not in raw:
                problems.append(f"{where}: needs a unit, even if it is empty")
            ranges = _ranges(raw, where, problems)
            critical_low, critical_high = raw.get("critical_low"), raw.get("critical_high")
            for reference in ranges:
                if critical_low is not None and reference.low is not None and critical_low >= reference.low:
                    problems.append(f"{where}: critical low {critical_low} is not below the reference range")
                if critical_high is not None and reference.high is not None and critical_high <= reference.high:
                    problems.append(f"{where}: critical high {critical_high} is not above the reference range")
            analytes.append(
                Analyte(
                    code=raw["code"],
                    name=raw["name"],
                    unit=raw.get("unit", ""),
                    decimals=int(raw.get("decimals", 1)),
                    ranges=ranges,
                    critical_low=critical_low,
                    critical_high=critical_high,
                    note=raw.get("note"),
                )
            )
        if not analytes:
            problems.append(f"panel {code}: needs at least one analyte")
        panels[code] = Panel(
            code=code, name=raw_panel["name"], specimen=raw_panel.get("specimen", ""), analytes=tuple(analytes)
        )
    if not document.get("version"):
        problems.append("the catalogue needs a version")
    if not panels:
        problems.append("the catalogue needs at least one panel")
    if problems:
        raise LabCatalogueError("Invalid laboratory catalogue: " + "; ".join(problems))
    return LabCatalogue(version=document["version"], notice=document.get("notice", ""), panels=panels)


def load_catalogue(path: Path) -> LabCatalogue:
    with path.open(encoding="utf-8") as handle:
        return parse_catalogue(json.load(handle))


@lru_cache
def get_catalogue() -> LabCatalogue:
    return load_catalogue(get_settings().LAB_CATALOGUE_PATH)

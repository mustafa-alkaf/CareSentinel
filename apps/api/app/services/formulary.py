"""The curated formulary in data/formulary/formulary.json: drug classes, drugs and interaction rules.

The file is validated when it is loaded, so a broken rule stops the API from starting rather
than silently weakening the prescribing checks.
"""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.models.medication import AlertSeverity


class FormularyError(ValueError):
    pass


@dataclass(frozen=True)
class DrugClass:
    code: str
    name: str
    duplicate_severity: AlertSeverity | None
    cross_reactive: tuple[str, ...]
    # False for broad groupings (e.g. all antibacterials): an allergy to one member says nothing about the others.
    allergy_class: bool


@dataclass(frozen=True)
class Product:
    strength: str
    form: str
    route: str


@dataclass(frozen=True)
class Drug:
    code: str
    name: str
    synonyms: tuple[str, ...]
    classes: tuple[str, ...]
    products: tuple[Product, ...]
    caution: str | None

    def allergy_classes(self, formulary: "Formulary") -> set[str]:
        return {c for c in self.classes if formulary.classes[c].allergy_class}

    @property
    def selectors(self) -> frozenset[str]:
        return frozenset({f"drug:{self.code}", *(f"class:{c}" for c in self.classes)})


@dataclass(frozen=True)
class InteractionRule:
    id: str
    a: frozenset[str]
    b: frozenset[str]
    severity: AlertSeverity
    effect: str
    advice: str

    def applies(self, first: Drug, second: Drug) -> bool:
        if first.code == second.code:
            return False  # the same drug twice is a duplicate, not an interaction
        one, two = first.selectors, second.selectors
        return bool((self.a & one and self.b & two) or (self.a & two and self.b & one))


@dataclass(frozen=True)
class Formulary:
    version: str
    notice: str
    classes: dict[str, DrugClass]
    drugs: dict[str, Drug]
    rules: tuple[InteractionRule, ...]

    def drug(self, code: str) -> Drug:
        try:
            return self.drugs[code]
        except KeyError:
            raise FormularyError(f"'{code}' is not in the formulary") from None

    def search(self, query: str, limit: int = 20) -> list[Drug]:
        """Drugs whose name, alternative name or class matches, best matches first."""
        q = _normalise(query)
        if not q:
            return []
        ranked: list[tuple[int, str, Drug]] = []
        for drug in self.drugs.values():
            names = [_normalise(drug.name), *(_normalise(s) for s in drug.synonyms)]
            class_names = [_normalise(self.classes[c].name) for c in drug.classes]
            if any(n.startswith(q) for n in names):
                rank = 0
            elif any(q in n for n in names):
                rank = 1
            elif any(q in n for n in class_names) or any(c.startswith(q) for c in drug.classes):
                rank = 2
            else:
                continue
            ranked.append((rank, drug.name, drug))
        return [drug for _, _, drug in sorted(ranked, key=lambda item: item[:2])[:limit]]

    def resolve_substance(self, substance: str) -> tuple[str | None, str | None]:
        """Map an allergy's free text ('Penicillin', 'codeine', 'NSAIDs') to a drug or a drug class."""
        text = _normalise(substance)
        for candidate in (text, text.removesuffix("s")):
            for drug in self.drugs.values():
                if candidate in {drug.code, _normalise(drug.name), *(_normalise(s) for s in drug.synonyms)}:
                    return drug.code, None
            for drug_class in self.classes.values():
                class_name = _normalise(drug_class.name)
                if candidate in {drug_class.code, class_name, class_name.removesuffix("s")}:
                    return None, drug_class.code
        return None, None


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _severity(value: Any, where: str, problems: list[str]) -> AlertSeverity | None:
    try:
        return AlertSeverity(value)
    except ValueError:
        problems.append(f"{where}: unknown severity {value!r}")
        return None


def parse_formulary(document: dict[str, Any]) -> Formulary:
    problems: list[str] = []
    classes: dict[str, DrugClass] = {}
    for item in document.get("classes", []):
        code = item["code"]
        if code in classes:
            problems.append(f"class {code}: defined twice")
        duplicate = item.get("duplicate_severity")
        classes[code] = DrugClass(
            code=code,
            name=item["name"],
            duplicate_severity=_severity(duplicate, f"class {code}", problems) if duplicate else None,
            cross_reactive=tuple(item.get("cross_reactive", [])),
            allergy_class=bool(item.get("allergy_class", True)),
        )
    for drug_class in classes.values():
        for other in drug_class.cross_reactive:
            if other not in classes:
                problems.append(f"class {drug_class.code}: cross-reacts with unknown class {other}")

    drugs: dict[str, Drug] = {}
    names: dict[str, str] = {}
    for item in document.get("drugs", []):
        code = item["code"]
        if code in drugs:
            problems.append(f"drug {code}: defined twice")
        for name in (code, item["name"], *item.get("synonyms", [])):
            owner = names.setdefault(_normalise(name), code)
            if owner != code:
                problems.append(f"drug {code}: name {name!r} is also used by {owner}")
        if not item.get("classes"):
            problems.append(f"drug {code}: needs at least one class")
        problems.extend(f"drug {code}: unknown class {c}" for c in item.get("classes", []) if c not in classes)
        if not item.get("products"):
            problems.append(f"drug {code}: needs at least one product")
        drugs[code] = Drug(
            code=code,
            name=item["name"],
            synonyms=tuple(item.get("synonyms", [])),
            classes=tuple(item.get("classes", [])),
            products=tuple(Product(**product) for product in item.get("products", [])),
            caution=item.get("caution"),
        )

    known = {f"drug:{c}" for c in drugs} | {f"class:{c}" for c in classes}
    rules: list[InteractionRule] = []
    for item in document.get("interactions", []):
        rule_id = item["id"]
        if any(r.id == rule_id for r in rules):
            problems.append(f"rule {rule_id}: defined twice")
        for side in ("a", "b"):
            if not item.get(side):
                problems.append(f"rule {rule_id}: side {side} is empty")
            problems.extend(f"rule {rule_id}: unknown selector {s}" for s in item.get(side, []) if s not in known)
        if not item.get("effect") or not item.get("advice"):
            problems.append(f"rule {rule_id}: needs an effect and advice")
        severity = _severity(item.get("severity"), f"rule {rule_id}", problems)
        if severity is not None:
            rules.append(
                InteractionRule(
                    id=rule_id,
                    a=frozenset(item.get("a", [])),
                    b=frozenset(item.get("b", [])),
                    severity=severity,
                    effect=item.get("effect", ""),
                    advice=item.get("advice", ""),
                )
            )
    if not document.get("version"):
        problems.append("the formulary needs a version")
    if problems:
        raise FormularyError("Invalid formulary: " + "; ".join(problems))
    return Formulary(
        version=document["version"],
        notice=document.get("notice", ""),
        classes=classes,
        drugs=drugs,
        rules=tuple(rules),
    )


def load_formulary(path: Path) -> Formulary:
    with path.open(encoding="utf-8") as handle:
        return parse_formulary(json.load(handle))


@lru_cache
def get_formulary() -> Formulary:
    return load_formulary(get_settings().FORMULARY_PATH)

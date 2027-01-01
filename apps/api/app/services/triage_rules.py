"""The red-flag ruleset in data/triage/red-flags.yaml: vocabulary, rules and their conditions.

The file is validated when it is loaded, so a typo in a symptom name stops the API from starting
rather than silently switching a safety rule off. See docs/adr/0012 for the reasoning.

Conditions are evaluated in three-valued (Kleene) logic. A condition about something nobody has
asked about is *unknown*, never false: a rule that cannot be decided is reported as such, with
the questions that would decide it, instead of quietly not firing.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings
from app.models.assessment import UrgencyLevel

# A red flag escalates; it never reassures. Rules may therefore only raise these two levels,
# and the lower levels are left to the model and the clinician.
RED_FLAG_LEVELS = (UrgencyLevel.URGENT, UrgencyLevel.EMERGENCY)
URGENCY_ORDER = (UrgencyLevel.ROUTINE, UrgencyLevel.SOON, UrgencyLevel.URGENT, UrgencyLevel.EMERGENCY)
RULE_ID_PREFIX = "rf-"


class RulesetError(ValueError):
    """The ruleset file is malformed, and the rules it holds cannot be trusted."""


class Truth(StrEnum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


def highest(levels: Iterable[UrgencyLevel]) -> UrgencyLevel | None:
    """The most urgent of the levels, or None when there are none."""
    ordered = sorted(levels, key=URGENCY_ORDER.index)
    return ordered[-1] if ordered else None


@dataclass(frozen=True)
class Presentation:
    """What is known about one person at one moment.

    `symptoms` are present, `denied` were asked about and ruled out. Anything in neither is
    unknown unless `history_is_complete` says the symptom history was taken systematically, in
    which case an unlisted symptom counts as absent. A free-text complaint leaves it False.
    """

    symptoms: frozenset[str] = frozenset()
    denied: frozenset[str] = frozenset()
    observations: Mapping[str, float] = field(default_factory=dict)
    facts: Mapping[str, bool] = field(default_factory=dict)
    history_is_complete: bool = False

    def symptom(self, name: str) -> Truth:
        if name in self.symptoms:
            return Truth.TRUE
        if name in self.denied or self.history_is_complete:
            return Truth.FALSE
        return Truth.UNKNOWN

    def fact(self, name: str) -> Truth:
        value = self.facts.get(name)
        if value is None:
            return Truth.UNKNOWN
        return Truth.TRUE if value else Truth.FALSE


@dataclass(frozen=True)
class Evaluation:
    """A condition's truth, and the facts that would settle it if it came out unknown."""

    truth: Truth
    missing: frozenset[str] = frozenset()

    @property
    def is_true(self) -> bool:
        return self.truth is Truth.TRUE


def _combine(parts: Sequence[Evaluation], *, decisive: Truth, otherwise: Truth) -> Evaluation:
    """Kleene AND (decisive FALSE) and OR (decisive TRUE) over already-evaluated parts.

    Only the parts that are themselves unknown contribute missing facts, so a branch that is
    already satisfied never asks a question the answer cannot change.
    """
    if any(part.truth is decisive for part in parts):
        return Evaluation(decisive)
    unknown = [part for part in parts if part.truth is Truth.UNKNOWN]
    if unknown:
        return Evaluation(Truth.UNKNOWN, frozenset().union(*(part.missing for part in unknown)))
    return Evaluation(otherwise)


class Condition(ABC):
    """One node of a rule's `when` expression."""

    @abstractmethod
    def evaluate(self, presentation: Presentation) -> Evaluation: ...

    @abstractmethod
    def references(self) -> set[str]:
        """Every vocabulary key the node reads, as `symptom:x`, `fact:x` or `observation:x`."""


@dataclass(frozen=True)
class SymptomCondition(Condition):
    name: str

    def evaluate(self, presentation: Presentation) -> Evaluation:
        truth = presentation.symptom(self.name)
        return Evaluation(truth, frozenset({f"symptom:{self.name}"}) if truth is Truth.UNKNOWN else frozenset())

    def references(self) -> set[str]:
        return {f"symptom:{self.name}"}


@dataclass(frozen=True)
class FactCondition(Condition):
    name: str

    def evaluate(self, presentation: Presentation) -> Evaluation:
        truth = presentation.fact(self.name)
        return Evaluation(truth, frozenset({f"fact:{self.name}"}) if truth is Truth.UNKNOWN else frozenset())

    def references(self) -> set[str]:
        return {f"fact:{self.name}"}


@dataclass(frozen=True)
class ObservationCondition(Condition):
    name: str
    at_least: float | None
    at_most: float | None

    def evaluate(self, presentation: Presentation) -> Evaluation:
        value = presentation.observations.get(self.name)
        if value is None:
            return Evaluation(Truth.UNKNOWN, frozenset({f"observation:{self.name}"}))
        if self.at_least is not None and value < self.at_least:
            return Evaluation(Truth.FALSE)
        if self.at_most is not None and value > self.at_most:
            return Evaluation(Truth.FALSE)
        return Evaluation(Truth.TRUE)

    def references(self) -> set[str]:
        return {f"observation:{self.name}"}


@dataclass(frozen=True)
class AllCondition(Condition):
    parts: tuple[Condition, ...]

    def evaluate(self, presentation: Presentation) -> Evaluation:
        return _combine(
            [part.evaluate(presentation) for part in self.parts], decisive=Truth.FALSE, otherwise=Truth.TRUE
        )

    def references(self) -> set[str]:
        return set().union(*(part.references() for part in self.parts))


@dataclass(frozen=True)
class AnyCondition(Condition):
    parts: tuple[Condition, ...]

    def evaluate(self, presentation: Presentation) -> Evaluation:
        return _combine(
            [part.evaluate(presentation) for part in self.parts], decisive=Truth.TRUE, otherwise=Truth.FALSE
        )

    def references(self) -> set[str]:
        return set().union(*(part.references() for part in self.parts))


@dataclass(frozen=True)
class NotCondition(Condition):
    part: Condition

    def evaluate(self, presentation: Presentation) -> Evaluation:
        inner = self.part.evaluate(presentation)
        if inner.truth is Truth.UNKNOWN:
            return inner
        return Evaluation(Truth.FALSE if inner.truth is Truth.TRUE else Truth.TRUE)

    def references(self) -> set[str]:
        return self.part.references()


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    publisher: str
    url: str | None


@dataclass(frozen=True)
class ObservationSpec:
    name: str
    label: str
    unit: str
    minimum: float
    maximum: float
    #: True when a person can answer this themselves: their age, how many weeks pregnant they are,
    #: how long something has been going on. Everything else needs a cuff, a thermometer, an
    #: oximeter or a glucose meter, so it may only be asked of somebody holding one — which is why
    #: this defaults to False: an observation added here without a decision is not asked of a
    #: patient, and a remembered or guessed vital sign is worse for the rules than a missing one.
    self_reported: bool = False

    def accepts(self, value: float) -> bool:
        return self.minimum <= value <= self.maximum

    def describe(self, value: float) -> str:
        shown = f"{value:g}"
        return f"{self.label} {shown} {self.unit}".replace(" °C", "°C").replace(" %", "%")


@dataclass(frozen=True)
class TermSpec:
    """A symptom or a yes/no fact: something a person can be asked about."""

    name: str
    label: str
    question: str
    dataset_column: str | None = None


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    level: UrgencyLevel
    category: str
    source: str
    rationale: str
    advice: str
    when: Condition

    def evaluate(self, presentation: Presentation) -> Evaluation:
        return self.when.evaluate(presentation)


@dataclass(frozen=True)
class Ruleset:
    version: str
    notice: str
    sources: Mapping[str, Source]
    observations: Mapping[str, ObservationSpec]
    facts: Mapping[str, TermSpec]
    symptoms: Mapping[str, TermSpec]
    rules: tuple[Rule, ...]

    def rule(self, rule_id: str) -> Rule:
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        raise KeyError(rule_id)

    def question_for(self, key: str) -> str:
        """The question to put to the person for a `symptom:`, `fact:` or `observation:` key."""
        kind, _, name = key.partition(":")
        if kind == "symptom":
            return self.symptoms[name].question
        if kind == "fact":
            return self.facts[name].question
        if kind == "observation":
            observation = self.observations[name]
            # The label is used as written: lowering it would turn NEWS2 into news2.
            return f"Record {observation.label} ({observation.unit})"
        raise KeyError(key)

    def prune_observations(self, values: Mapping[str, float]) -> dict[str, float]:
        """Drop values outside an observation's plausible range, and names we do not know.

        A mistyped observation must not fire a rule, and must not silence one either: dropping
        it leaves the rule unknown, which is reported rather than ignored.
        """
        return {
            name: value
            for name, value in values.items()
            if name in self.observations and self.observations[name].accepts(value)
        }


def _text(document: Mapping[str, Any], key: str, where: str, problems: list[str]) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{where}: {key} must be a non-empty string")
        return ""
    return " ".join(value.split())


def _number(value: Any, where: str, problems: list[str]) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        problems.append(f"{where}: expected a number, got {value!r}")
        return None
    return float(value)


def _flag(value: Any, where: str, problems: list[str]) -> bool:
    """An optional yes/no. Absent means no; anything that is not a boolean is a mistake, not a no."""
    if value is None:
        return False
    if not isinstance(value, bool):
        problems.append(f"{where}: expected true or false, got {value!r}")
        return False
    return value


def _sequence(document: Mapping[str, Any], key: str, problems: list[str], *, required: bool = True) -> list[Any]:
    """The named list, or an empty one with a problem recorded. Vocabulary sections may be empty."""
    value = document.get(key, [] if not required else None)
    if not isinstance(value, list) or (required and not value):
        problems.append(f"{key} must be a non-empty list")
        return []
    return value


_CONDITION_KEYS = frozenset({"symptom", "any_symptom", "observation", "fact", "all", "any", "not"})


def _parse_condition(node: Any, where: str, problems: list[str]) -> Condition:
    """Build one condition node, appending a problem and returning a never-true node on error."""
    unsatisfiable = AnyCondition(())  # an empty `any` is false, so a broken rule can never fire
    if not isinstance(node, dict):
        problems.append(f"{where}: a condition must be a mapping, got {node!r}")
        return unsatisfiable
    present = _CONDITION_KEYS & set(node)
    if len(present) != 1:
        problems.append(f"{where}: a condition needs exactly one of {sorted(_CONDITION_KEYS)}, found {sorted(present)}")
        return unsatisfiable
    key = next(iter(present))
    value = node[key]
    extra = set(node) - {key} - ({"at_least", "at_most"} if key == "observation" else set())
    if extra:
        problems.append(f"{where}: unexpected keys {sorted(extra)} on a {key} condition")
    if key in {"symptom", "fact"}:
        if not isinstance(value, str):
            problems.append(f"{where}: {key} must name one term")
            return unsatisfiable
        return SymptomCondition(value) if key == "symptom" else FactCondition(value)
    if key == "any_symptom":
        if not isinstance(value, list) or len(value) < 2 or not all(isinstance(item, str) for item in value):
            problems.append(f"{where}: any_symptom must list two or more symptom names")
            return unsatisfiable
        return AnyCondition(tuple(SymptomCondition(item) for item in value))
    if key == "observation":
        if not isinstance(value, str):
            problems.append(f"{where}: observation must name one measurement")
            return unsatisfiable
        if "at_least" not in node and "at_most" not in node:
            problems.append(f"{where}: observation {value} needs at_least, at_most, or both")
            return unsatisfiable
        bounds = {
            bound: _number(node[bound], f"{where}.{bound}", problems)
            for bound in ("at_least", "at_most")
            if bound in node
        }
        return ObservationCondition(value, bounds.get("at_least"), bounds.get("at_most"))
    if key == "not":
        return NotCondition(_parse_condition(value, f"{where}.not", problems))
    if not isinstance(value, list) or len(value) < 2:
        problems.append(f"{where}: {key} must list two or more conditions")
        return unsatisfiable
    parts = tuple(_parse_condition(item, f"{where}.{key}[{index}]", problems) for index, item in enumerate(value))
    return AllCondition(parts) if key == "all" else AnyCondition(parts)


def _parse_terms(document: Mapping[str, Any], key: str, problems: list[str]) -> dict[str, TermSpec]:
    terms: dict[str, TermSpec] = {}
    for index, entry in enumerate(_sequence(document, key, problems, required=False)):
        where = f"{key}[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        name = _text(entry, "name", where, problems)
        spec = TermSpec(
            name=name,
            label=_text(entry, "label", where, problems),
            question=_text(entry, "question", where, problems),
            dataset_column=entry.get("dataset_column"),
        )
        if spec.dataset_column is not None and not isinstance(spec.dataset_column, str):
            problems.append(f"{where}: dataset_column must be a string")
        if name in terms:
            problems.append(f"{where}: {name} is declared twice")
        elif name:
            terms[name] = spec
    return terms


def _parse_observations(document: Mapping[str, Any], problems: list[str]) -> dict[str, ObservationSpec]:
    observations: dict[str, ObservationSpec] = {}
    for index, entry in enumerate(_sequence(document, "observations", problems, required=False)):
        where = f"observations[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        name = _text(entry, "name", where, problems)
        minimum = _number(entry.get("min"), f"{where}.min", problems)
        maximum = _number(entry.get("max"), f"{where}.max", problems)
        if minimum is not None and maximum is not None and minimum >= maximum:
            problems.append(f"{where}: min must be below max")
        if name in observations:
            problems.append(f"{where}: {name} is declared twice")
        elif name:
            observations[name] = ObservationSpec(
                name=name,
                label=_text(entry, "label", where, problems),
                unit=_text(entry, "unit", where, problems),
                minimum=minimum if minimum is not None else 0.0,
                maximum=maximum if maximum is not None else 0.0,
                self_reported=_flag(entry.get("self_reported"), f"{where}.self_reported", problems),
            )
    return observations


def _parse_sources(document: Mapping[str, Any], problems: list[str]) -> dict[str, Source]:
    sources: dict[str, Source] = {}
    for index, entry in enumerate(_sequence(document, "sources", problems)):
        where = f"sources[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        identifier = _text(entry, "id", where, problems)
        url = entry.get("url")
        if url is not None and not (isinstance(url, str) and url.startswith("https://")):
            problems.append(f"{where}: url must be an https address")
            url = None
        if identifier in sources:
            problems.append(f"{where}: {identifier} is declared twice")
        elif identifier:
            sources[identifier] = Source(
                id=identifier,
                title=_text(entry, "title", where, problems),
                publisher=_text(entry, "publisher", where, problems),
                url=url,
            )
    return sources


def _parse_rules(document: Mapping[str, Any], problems: list[str]) -> tuple[list[Rule], set[str]]:
    rules: list[Rule] = []
    seen: set[str] = set()
    referenced: set[str] = set()
    for index, entry in enumerate(_sequence(document, "rules", problems)):
        where = f"rules[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        identifier = _text(entry, "id", where, problems)
        where = f"rule {identifier or index}"
        if identifier and not identifier.startswith(RULE_ID_PREFIX):
            problems.append(f"{where}: rule ids start with {RULE_ID_PREFIX!r}")
        if identifier in seen:
            problems.append(f"{where}: id is used twice")
        seen.add(identifier)
        raw_level = entry.get("level")
        level = next((item for item in RED_FLAG_LEVELS if item.value == raw_level), None)
        if level is None:
            allowed = [item.value for item in RED_FLAG_LEVELS]
            problems.append(f"{where}: level must be one of {allowed}, got {raw_level!r}")
        if "when" not in entry:
            problems.append(f"{where}: needs a when condition")
            continue
        condition = _parse_condition(entry["when"], f"{where}.when", problems)
        referenced |= condition.references()
        if level is None or not identifier:
            continue
        rules.append(
            Rule(
                id=identifier,
                title=_text(entry, "title", where, problems),
                level=level,
                category=_text(entry, "category", where, problems),
                source=_text(entry, "source", where, problems),
                rationale=_text(entry, "rationale", where, problems),
                advice=_text(entry, "advice", where, problems),
                when=condition,
            )
        )
    return rules, referenced


def _check_vocabulary(ruleset: Ruleset, referenced: set[str], problems: list[str]) -> None:
    declared = {
        **{f"symptom:{name}": name for name in ruleset.symptoms},
        **{f"fact:{name}": name for name in ruleset.facts},
        **{f"observation:{name}": name for name in ruleset.observations},
    }
    for key in sorted(referenced - set(declared)):
        problems.append(f"{key} is used by a rule but is not declared in the vocabulary")
    # An unused entry is usually a renamed rule that no longer reads it, or a rule that was
    # meant to and does not. Either way the file should say what it means.
    for key in sorted(set(declared) - referenced):
        problems.append(f"{key} is declared but no rule uses it")
    for rule in ruleset.rules:
        if rule.source not in ruleset.sources:
            problems.append(f"rule {rule.id}: source {rule.source!r} is not declared")
    for rule in ruleset.rules:
        for condition in _walk(rule.when):
            if not isinstance(condition, ObservationCondition):
                continue
            spec = ruleset.observations.get(condition.name)
            if spec is None:
                continue
            for bound in (condition.at_least, condition.at_most):
                if bound is not None and not spec.accepts(bound):
                    problems.append(
                        f"rule {rule.id}: {bound:g} is outside the plausible range for {condition.name} "
                        f"({spec.minimum:g}–{spec.maximum:g} {spec.unit})"
                    )


def _walk(condition: Condition) -> Iterable[Condition]:
    yield condition
    if isinstance(condition, AllCondition | AnyCondition):
        for part in condition.parts:
            yield from _walk(part)
    elif isinstance(condition, NotCondition):
        yield from _walk(condition.part)


def _leaves(condition: Condition) -> Iterable[Condition]:
    """The condition's leaves, with a `not` taken whole: its child alone has the opposite sense."""
    if isinstance(condition, AllCondition | AnyCondition):
        for part in condition.parts:
            yield from _leaves(part)
    else:
        yield condition


def has_satisfied_leaf(condition: Condition, presentation: Presentation) -> bool:
    """True when at least one of the condition's leaves is already satisfied.

    An undecided rule with a satisfied leaf is one answer away from firing. One with none is not
    engaged by this presentation at all. The difference is what lets a clinician see the rules
    that could not be ruled out, rather than every rule in the file.
    """
    return any(leaf.evaluate(presentation).is_true for leaf in _leaves(condition))


def parse_ruleset(document: Any) -> Ruleset:
    """Validate the whole document and return the ruleset, or raise with every problem listed."""
    problems: list[str] = []
    if not isinstance(document, dict):
        raise RulesetError("The ruleset must be a mapping")
    rules, referenced = _parse_rules(document, problems)
    ruleset = Ruleset(
        version=_text(document, "version", "ruleset", problems),
        notice=_text(document, "notice", "ruleset", problems),
        sources=_parse_sources(document, problems),
        observations=_parse_observations(document, problems),
        facts=_parse_terms(document, "facts", problems),
        symptoms=_parse_terms(document, "symptoms", problems),
        rules=tuple(rules),
    )
    _check_vocabulary(ruleset, referenced, problems)
    if problems:
        raise RulesetError("Invalid red-flag ruleset:\n- " + "\n- ".join(problems))
    return ruleset


def load_ruleset(path: Path) -> Ruleset:
    with path.open(encoding="utf-8") as handle:
        return parse_ruleset(yaml.safe_load(handle))


@lru_cache
def get_ruleset() -> Ruleset:
    return load_ruleset(get_settings().RED_FLAG_RULES_PATH)

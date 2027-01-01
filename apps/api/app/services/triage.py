"""The red-flag engine: it runs the ruleset over one presentation and reports what it found.

The engine is the first stage of the triage pipeline and the only one allowed to raise urgency
on its own. It is deterministic, has no model in it, and produces three things:

* the rules that fired, and the highest level among them;
* the rules that could not be decided *and could still raise the level*, which is the honest
  answer to "is that all?";
* the questions and measurements that would decide them, which is what the symptom interview in
  the next phase asks next.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.models.assessment import UrgencyLevel
from app.models.clinical import Consciousness, VitalSigns
from app.services.triage_rules import (
    URGENCY_ORDER,
    Evaluation,
    Presentation,
    Rule,
    Ruleset,
    Truth,
    get_ruleset,
    has_satisfied_leaf,
    highest,
)

LEVEL_SUMMARY = {
    UrgencyLevel.EMERGENCY: "Emergency: needs help now.",
    UrgencyLevel.URGENT: "Urgent: needs to be seen within 24 hours.",
    UrgencyLevel.SOON: "Needs an appointment in the next few days.",
    UrgencyLevel.ROUTINE: "Routine.",
}


@dataclass(frozen=True)
class RuleOutcome:
    rule: Rule
    evaluation: Evaluation
    # True when part of the rule is already satisfied, so it is one answer away from firing.
    partially_matched: bool = False

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(sorted(self.evaluation.missing))


@dataclass(frozen=True)
class Question:
    """Something to ask or measure, and the most urgent rule waiting on the answer."""

    key: str
    text: str
    level: UrgencyLevel
    rule_ids: tuple[str, ...]


@dataclass(frozen=True)
class RedFlagAssessment:
    ruleset_version: str
    level: UrgencyLevel | None
    fired: tuple[RuleOutcome, ...]
    undecided: tuple[RuleOutcome, ...]
    questions: tuple[Question, ...]
    ignored_observations: tuple[str, ...]

    @property
    def triggered(self) -> bool:
        return bool(self.fired)

    @property
    def near_misses(self) -> tuple[RuleOutcome, ...]:
        """Undecided rules that are already part-way matched: the ones worth showing."""
        return tuple(outcome for outcome in self.undecided if outcome.partially_matched)

    def summary(self) -> str:
        if not self.fired:
            near = len(self.near_misses)
            if near:
                return f"No red flag fired; {near} could not be ruled out without more information."
            if self.undecided:
                return "No red flag fired; nothing recorded so far engages a rule."
            return "No red flag fired."
        assert self.level is not None
        titles = ", ".join(outcome.rule.title for outcome in self.fired[:3])
        more = f" (+{len(self.fired) - 3} more)" if len(self.fired) > 3 else ""
        return f"{LEVEL_SUMMARY[self.level]} {titles}{more}."

    def matched_rules(self) -> list[dict[str, object]]:
        """A record of what fired, for TriageResult.matched_rules, replayable after a rule change."""
        return [
            {
                "id": outcome.rule.id,
                "title": outcome.rule.title,
                "level": outcome.rule.level.value,
                "category": outcome.rule.category,
                "source": outcome.rule.source,
                "advice": outcome.rule.advice,
            }
            for outcome in self.fired
        ]


def _rank(level: UrgencyLevel) -> int:
    return URGENCY_ORDER.index(level)


def _questions(ruleset: Ruleset, undecided: Iterable[RuleOutcome]) -> tuple[Question, ...]:
    levels: dict[str, UrgencyLevel] = {}
    rules: dict[str, list[str]] = {}
    counts: Counter[str] = Counter()
    near: Counter[str] = Counter()
    for outcome in undecided:
        for key in outcome.evaluation.missing:
            counts[key] += 1
            near[key] += int(outcome.partially_matched)
            rules.setdefault(key, []).append(outcome.rule.id)
            known = levels.get(key)
            if known is None or _rank(outcome.rule.level) > _rank(known):
                levels[key] = outcome.rule.level
    questions = [
        Question(key=key, text=ruleset.question_for(key), level=levels[key], rule_ids=tuple(sorted(rules[key])))
        for key in levels
    ]
    # Most urgent first; then the answers that would settle a rule already part-way matched,
    # then those that unblock the most rules. The key keeps ties stable.
    questions.sort(
        key=lambda question: (
            -_rank(question.level),
            -near[question.key],
            -counts[question.key],
            question.key,
        )
    )
    return tuple(questions)


def assess(presentation: Presentation, ruleset: Ruleset | None = None) -> RedFlagAssessment:
    """Run every rule over the presentation."""
    ruleset = ruleset or get_ruleset()
    ignored = tuple(sorted(set(presentation.observations) - set(ruleset.prune_observations(presentation.observations))))
    if ignored:
        presentation = Presentation(
            symptoms=presentation.symptoms,
            denied=presentation.denied,
            observations=ruleset.prune_observations(presentation.observations),
            facts=presentation.facts,
            history_is_complete=presentation.history_is_complete,
        )
    fired: list[RuleOutcome] = []
    unknown: list[RuleOutcome] = []
    for rule in ruleset.rules:
        evaluation = rule.evaluate(presentation)
        if evaluation.truth is Truth.TRUE:
            fired.append(RuleOutcome(rule, evaluation))
        elif evaluation.truth is Truth.UNKNOWN:
            unknown.append(RuleOutcome(rule, evaluation, has_satisfied_leaf(rule.when, presentation)))
    level = highest(outcome.rule.level for outcome in fired)
    # An undecided rule only matters while its answer could still raise the level.
    undecided = [outcome for outcome in unknown if level is None or _rank(outcome.rule.level) > _rank(level)]
    by_level = sorted(fired, key=lambda outcome: (-_rank(outcome.rule.level), outcome.rule.id))
    return RedFlagAssessment(
        ruleset_version=ruleset.version,
        level=level,
        fired=tuple(by_level),
        undecided=tuple(sorted(undecided, key=lambda outcome: (-_rank(outcome.rule.level), outcome.rule.id))),
        questions=_questions(ruleset, undecided),
        ignored_observations=ignored,
    )


def observations_from_vitals(vitals: VitalSigns) -> dict[str, float]:
    """The measurements a recorded set of observations contributes to the rules.

    Observations marked as entered in error contribute nothing. NEWS2 is taken as it was stored
    at the time, never recomputed, so a later change to the chart cannot rewrite a past triage.
    """
    if vitals.entered_in_error:
        return {}
    values: dict[str, float | int | None] = {
        "respiratory_rate": vitals.respiratory_rate,
        "spo2": vitals.spo2,
        "heart_rate": vitals.heart_rate,
        "systolic_bp": vitals.systolic_bp,
        "temperature_c": vitals.temperature_c,
        "news2_score": vitals.news2_score,
    }
    return {name: float(value) for name, value in values.items() if value is not None}


def symptoms_from_vitals(vitals: VitalSigns) -> dict[str, bool]:
    """Consciousness is recorded once, as an ACVPU level, and several rules read it as a symptom.

    Recording a level answers all of these at once, including negatively: someone recorded as
    alert is not unresponsive, so the rules that ask do not stay undecided.
    """
    if vitals.entered_in_error or vitals.consciousness is None:
        return {}
    level = vitals.consciousness
    return {
        "unresponsive": level is Consciousness.UNRESPONSIVE,
        "coma": level is Consciousness.UNRESPONSIVE,
        "new_confusion": level is Consciousness.NEW_CONFUSION,
        "altered_sensorium": level is not Consciousness.ALERT,
    }


def presentation_from_record(
    vitals: VitalSigns | None,
    age_years: float | None = None,
    symptoms: Mapping[str, bool] | None = None,
    facts: Mapping[str, bool] | None = None,
) -> Presentation:
    """Build a presentation from what the clinic has recorded.

    The symptom history from a consultation is never assumed complete: a symptom nobody wrote
    down is unknown, not absent, so the rules that depend on it are reported as undecided.
    """
    observations: dict[str, float] = {}
    derived: dict[str, bool] = {}
    if vitals is not None:
        observations.update(observations_from_vitals(vitals))
        derived.update(symptoms_from_vitals(vitals))
    if age_years is not None:
        observations["age_years"] = age_years
        observations["age_months"] = age_years * 12
    stated = dict(symptoms or {})
    merged = {**derived, **stated}  # anything written down wins over a value derived from vitals
    return Presentation(
        symptoms=frozenset(name for name, present in merged.items() if present),
        denied=frozenset(name for name, present in merged.items() if not present),
        observations=observations,
        facts=dict(facts or {}),
        history_is_complete=False,
    )


@dataclass(frozen=True, slots=True)
class ModelSymptoms:
    """What the classifier can be told, and what had to be left out.

    The rules and the classifier speak different vocabularies on purpose: the rules were written
    for this clinic, the classifier was trained on a public dataset, and `dataset_column` in the
    rule file is the only place the two are tied together. A symptom with no column is dropped
    here rather than guessed at — and reported, because a red flag the classifier never heard
    about is exactly the kind of gap that should be visible rather than silently absorbed.
    """

    columns: tuple[str, ...] = ()
    #: Symptoms the rules know and the dataset has no column for.
    unmapped: tuple[str, ...] = ()


def model_symptoms(symptoms: Iterable[str], ruleset: Ruleset | None = None) -> ModelSymptoms:
    """Translate rule-set symptom names into the classifier's column names."""
    rules = ruleset or get_ruleset()
    columns: list[str] = []
    unmapped: list[str] = []
    for name in sorted(set(symptoms)):
        spec = rules.symptoms.get(name)
        column = spec.dataset_column if spec is not None else None
        (columns if column else unmapped).append(column or name)
    return ModelSymptoms(columns=tuple(dict.fromkeys(columns)), unmapped=tuple(unmapped))

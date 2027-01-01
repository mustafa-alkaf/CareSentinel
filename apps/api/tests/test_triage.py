"""The red-flag ruleset, its three-valued logic, and the engine that runs it."""

import csv
from datetime import UTC, datetime

import pytest

from app.core.config import get_settings
from app.models.assessment import UrgencyLevel
from app.models.clinical import Consciousness, VitalSigns
from app.services import triage
from app.services.triage_rules import (
    Condition,
    FactCondition,
    NotCondition,
    ObservationCondition,
    Presentation,
    RulesetError,
    SymptomCondition,
    Truth,
    get_ruleset,
    parse_ruleset,
)
from app.services.triage_rules import _parse_condition as parse_condition

# --- The shipped ruleset ---------------------------------------------------------------


def test_the_shipped_ruleset_is_valid_and_internally_consistent():
    ruleset = get_ruleset()
    assert ruleset.version and len(ruleset.rules) >= 40
    assert {rule.level for rule in ruleset.rules} == {UrgencyLevel.EMERGENCY, UrgencyLevel.URGENT}
    for rule in ruleset.rules:
        assert rule.title and rule.category and rule.rationale and rule.advice
        assert rule.source in ruleset.sources
        assert rule.rationale.endswith(".") and rule.advice.endswith(".")
    for term in (*ruleset.symptoms.values(), *ruleset.facts.values()):
        assert term.question.endswith("?"), term.name


def test_every_symptom_linked_to_the_dataset_names_a_real_column():
    """A broken link would split the vocabulary the rules and the baseline model share."""
    with (get_settings().SYMPTOM_DATA_DIR / "Training.csv").open(encoding="utf-8-sig") as handle:
        columns = set(next(csv.reader(handle)))
    linked = {term.name: term.dataset_column for term in get_ruleset().symptoms.values() if term.dataset_column}
    assert linked, "the rules should share some vocabulary with the dataset"
    assert {name: column for name, column in linked.items() if column not in columns} == {}


def _witness(condition: Condition, presentation: dict, negated: bool = False) -> None:
    """Fill in whatever would satisfy the condition, following each leaf's own bounds."""
    if isinstance(condition, SymptomCondition):
        presentation["symptoms"].add(condition.name)
    elif isinstance(condition, FactCondition):
        presentation["facts"][condition.name] = not negated
    elif isinstance(condition, ObservationCondition):
        bound = condition.at_least if condition.at_least is not None else condition.at_most
        presentation["observations"].setdefault(condition.name, bound)
    elif isinstance(condition, NotCondition):
        _witness(condition.part, presentation, negated=not negated)
    else:
        for part in getattr(condition, "parts", ()):
            _witness(part, presentation, negated)


def test_every_rule_can_fire():
    """A rule nothing can satisfy is dead code dressed as a safety control."""
    for rule in get_ruleset().rules:
        draft: dict = {"symptoms": set(), "observations": {}, "facts": {}}
        _witness(rule.when, draft)
        presentation = Presentation(
            symptoms=frozenset(draft["symptoms"]),
            observations=draft["observations"],
            facts=draft["facts"],
        )
        assert rule.evaluate(presentation).is_true, f"{rule.id} cannot be satisfied by its own conditions"


# --- Validation ------------------------------------------------------------------------

_MINIMAL = {
    "version": "test",
    "notice": "Test ruleset.",
    "sources": [{"id": "src", "title": "A source", "publisher": "Someone"}],
    "observations": [{"name": "spo2", "label": "Oxygen saturation", "unit": "%", "min": 40, "max": 100}],
    "facts": [{"name": "pregnant", "label": "Pregnant", "question": "Are you pregnant?"}],
    "symptoms": [{"name": "cough", "label": "Cough", "question": "Do you have a cough?"}],
}


def _references(node: object) -> set[str]:
    """The vocabulary a raw `when` block reads, without parsing it."""
    if not isinstance(node, dict):
        return set()
    found: set[str] = set()
    for key, value in node.items():
        if key in {"symptom", "fact", "observation"} and isinstance(value, str):
            found.add(f"{key}:{value}")
        elif key == "any_symptom" and isinstance(value, list):
            found |= {f"symptom:{item}" for item in value if isinstance(item, str)}
        elif key in {"all", "any"} and isinstance(value, list):
            found |= set().union(set(), *(_references(item) for item in value))
        elif key == "not":
            found |= _references(value)
    return found


def _document(**overrides: object) -> dict[str, object]:
    """A test ruleset whose vocabulary is exactly what its rules use.

    Validation rejects a declared term no rule reads, which is the point of it; these fixtures
    therefore declare only what they need rather than switching the check off.
    """
    document = {**_MINIMAL, **overrides}
    rules = document.get("rules")
    if not isinstance(rules, list):
        return document
    used = set().union(set(), *(_references(rule.get("when")) for rule in rules if isinstance(rule, dict)))
    for section, prefix in (("observations", "observation"), ("facts", "fact"), ("symptoms", "symptom")):
        declared = document.get(section)
        if isinstance(declared, list):
            document[section] = [entry for entry in declared if f"{prefix}:{entry['name']}" in used]
    return document


def test_validation_reports_every_problem_at_once():
    document = _document(
        rules=[
            {"id": "no-prefix", "title": "T", "level": "emergency", "category": "c", "source": "src",
             "rationale": "R.", "advice": "A.", "when": {"symptom": "wheeze"}},
            {"id": "rf-a", "title": "T", "level": "self_care", "category": "c", "source": "src",
             "rationale": "R.", "advice": "A.", "when": {"symptom": "cough"}},
            {"id": "rf-a", "title": "T", "level": "urgent", "category": "c", "source": "missing",
             "rationale": "R.", "advice": "A.", "when": {"symptom": "cough", "fact": "pregnant"}},
            {"id": "rf-b", "title": "T", "level": "urgent", "category": "c", "source": "src",
             "rationale": "R.", "advice": "A.", "when": {"observation": "spo2", "at_most": 120}},
        ]
    )  # fmt: skip
    with pytest.raises(RulesetError) as error:
        parse_ruleset(document)
    message = str(error.value)
    for problem in (
        "rule ids start with 'rf-'",
        "symptom:wheeze is used by a rule but is not declared",
        "level must be one of ['urgent', 'emergency'], got 'self_care'",
        "source 'missing' is not declared",
        "a condition needs exactly one of",
        "id is used twice",
        "120 is outside the plausible range for spo2 (40–100 %)",
    ):
        assert problem in message, problem


def test_validation_rejects_vocabulary_no_rule_uses():
    document = {
        **_MINIMAL,
        "rules": [
            {"id": "rf-a", "title": "T", "level": "urgent", "category": "c", "source": "src",
             "rationale": "R.", "advice": "A.", "when": {"symptom": "cough"}}
        ],
    }  # fmt: skip
    with pytest.raises(RulesetError) as error:
        parse_ruleset(document)
    assert "fact:pregnant is declared but no rule uses it" in str(error.value)
    assert "observation:spo2 is declared but no rule uses it" in str(error.value)


@pytest.mark.parametrize(
    ("when", "problem"),
    [
        ({"observation": "spo2"}, "needs at_least, at_most, or both"),
        ({"any_symptom": ["cough"]}, "any_symptom must list two or more symptom names"),
        ({"all": [{"symptom": "cough"}]}, "all must list two or more conditions"),
        ({"symptom": "cough", "at_least": 2}, "unexpected keys ['at_least'] on a symptom condition"),
        ({"not": "cough"}, "a condition must be a mapping"),
        ({}, "a condition needs exactly one of"),
    ],
)
def test_validation_rejects_malformed_conditions(when, problem):
    document = _document(
        observations=[],
        facts=[],
        rules=[
            {"id": "rf-a", "title": "T", "level": "urgent", "category": "c", "source": "src",
             "rationale": "R.", "advice": "A.", "when": when}
        ],
    )  # fmt: skip
    with pytest.raises(RulesetError) as error:
        parse_ruleset(document)
    assert problem in str(error.value)


def test_a_rule_broken_in_a_way_validation_let_through_can_never_fire():
    """Belt and braces: a condition that failed to parse is built unsatisfiable, not permissive."""
    problems: list[str] = []
    condition = parse_condition({"nonsense": 1}, "x", problems)
    assert problems
    everything = Presentation(symptoms=frozenset({"cough"}), facts={"pregnant": True}, history_is_complete=True)
    assert condition.evaluate(everything).truth is Truth.FALSE


# --- Three-valued logic ------------------------------------------------------------------


def _ruleset(when: object, level: str = "emergency"):
    return parse_ruleset(
        _document(
            rules=[
                {
                    "id": "rf-t",
                    "title": "T",
                    "level": level,
                    "category": "c",
                    "source": "src",
                    "rationale": "R.",
                    "advice": "A.",
                    "when": when,
                }
            ],
            observations=[{"name": "spo2", "label": "Oxygen saturation", "unit": "%", "min": 40, "max": 100}],
        )  # fmt: skip
    )


def test_a_symptom_nobody_asked_about_is_unknown_not_absent():
    ruleset = _ruleset({"symptom": "cough"}, level="urgent")
    assert ruleset.rules[0].evaluate(Presentation()).truth is Truth.UNKNOWN
    assert ruleset.rules[0].evaluate(Presentation(denied=frozenset({"cough"}))).truth is Truth.FALSE
    assert ruleset.rules[0].evaluate(Presentation(history_is_complete=True)).truth is Truth.FALSE
    assert ruleset.rules[0].evaluate(Presentation(symptoms=frozenset({"cough"}))).truth is Truth.TRUE


def test_all_is_false_as_soon_as_one_part_is_false_even_with_unknowns():
    rule = _ruleset({"all": [{"symptom": "cough"}, {"fact": "pregnant"}]}).rules[0]
    assert rule.evaluate(Presentation(denied=frozenset({"cough"}))).truth is Truth.FALSE
    assert rule.evaluate(Presentation(symptoms=frozenset({"cough"}))).truth is Truth.UNKNOWN
    assert rule.evaluate(Presentation(symptoms=frozenset({"cough"}), facts={"pregnant": True})).is_true


def test_any_is_true_as_soon_as_one_part_is_true_even_with_unknowns():
    rule = _ruleset({"any": [{"symptom": "cough"}, {"fact": "pregnant"}]}).rules[0]
    assert rule.evaluate(Presentation(symptoms=frozenset({"cough"}))).is_true
    assert rule.evaluate(Presentation(denied=frozenset({"cough"}))).truth is Truth.UNKNOWN
    assert rule.evaluate(Presentation(denied=frozenset({"cough"}), facts={"pregnant": False})).truth is Truth.FALSE


def test_not_keeps_unknown_unknown():
    rule = _ruleset({"all": [{"symptom": "cough"}, {"not": {"fact": "pregnant"}}]}).rules[0]
    present = frozenset({"cough"})
    assert rule.evaluate(Presentation(symptoms=present)).truth is Truth.UNKNOWN
    assert rule.evaluate(Presentation(symptoms=present, facts={"pregnant": True})).truth is Truth.FALSE
    assert rule.evaluate(Presentation(symptoms=present, facts={"pregnant": False})).is_true


def test_only_the_undecided_parts_of_a_condition_are_reported_as_missing():
    rule = _ruleset(
        {"all": [{"symptom": "cough"}, {"any": [{"fact": "pregnant"}, {"observation": "spo2", "at_most": 91}]}]}
    ).rules[0]
    evaluation = rule.evaluate(Presentation(symptoms=frozenset({"cough"})))
    assert evaluation.missing == frozenset({"fact:pregnant", "observation:spo2"})
    # Once the measurement decides that branch, the question that cannot change it is dropped.
    settled = rule.evaluate(Presentation(symptoms=frozenset({"cough"}), observations={"spo2": 88}))
    assert settled.is_true and settled.missing == frozenset()


def test_an_observation_says_whether_a_person_can_report_it_themselves():
    """An age or a duration is self-reported; a blood pressure needs a cuff. The rule file decides,
    because the symptom interview has to know before it asks somebody at home for a number."""
    ruleset = get_ruleset()
    assert ruleset.observations["age_years"].self_reported
    assert ruleset.observations["symptom_duration_hours"].self_reported
    assert not ruleset.observations["systolic_bp"].self_reported
    # Saying nothing means no, so a new observation is never asked of a patient by accident.
    assert not _ruleset({"observation": "spo2", "at_most": 91}).observations["spo2"].self_reported


def test_a_self_reported_flag_that_is_not_a_yes_or_a_no_is_a_mistake():
    document = _document(
        rules=[
            {"id": "rf-t", "title": "T", "level": "emergency", "category": "c", "source": "src",
             "rationale": "R.", "advice": "A.", "when": {"observation": "spo2", "at_most": 91}}
        ],
        observations=[
            {"name": "spo2", "label": "Oxygen saturation", "unit": "%", "min": 40, "max": 100, "self_reported": "yes"}
        ],
    )  # fmt: skip
    with pytest.raises(RulesetError, match="expected true or false"):
        parse_ruleset(document)


def test_an_observation_outside_its_plausible_range_is_ignored_rather_than_acted_on():
    ruleset = _ruleset({"observation": "spo2", "at_most": 91})
    assessment = triage.assess(Presentation(observations={"spo2": 9}), ruleset)
    assert assessment.level is None
    assert assessment.ignored_observations == ("spo2",)
    assert assessment.undecided[0].missing == ("observation:spo2",)


# --- The engine ---------------------------------------------------------------------------


def test_the_most_urgent_level_wins_and_lower_undecided_rules_are_dropped():
    ruleset = parse_ruleset(
        _document(
            rules=[
                {
                    "id": "rf-emergency",
                    "title": "Emergency",
                    "level": "emergency",
                    "category": "c",
                    "source": "src",
                    "rationale": "R.",
                    "advice": "A.",
                    "when": {"observation": "spo2", "at_most": 91},
                },
                {
                    "id": "rf-urgent",
                    "title": "Urgent",
                    "level": "urgent",
                    "category": "c",
                    "source": "src",
                    "rationale": "R.",
                    "advice": "A.",
                    "when": {"all": [{"symptom": "cough"}, {"fact": "pregnant"}]},
                },
            ]
        )  # fmt: skip
    )
    assessment = triage.assess(Presentation(observations={"spo2": 88}, symptoms=frozenset({"cough"})), ruleset)
    assert assessment.level is UrgencyLevel.EMERGENCY and assessment.triggered
    # The urgent rule is still undecided, but no answer to it could raise the level further.
    assert assessment.undecided == () and assessment.questions == ()
    assert assessment.matched_rules() == [
        {"id": "rf-emergency", "title": "Emergency", "level": "emergency", "category": "c",
         "source": "src", "advice": "A."}
    ]  # fmt: skip


def test_questions_lead_with_the_most_urgent_rule_that_is_already_part_way_matched():
    assessment = triage.assess(Presentation(symptoms=frozenset({"chest_pain"}), observations={"age_years": 55}))
    assert assessment.level is None and not assessment.triggered
    assert {outcome.rule.id for outcome in assessment.near_misses} >= {"rf-acute-coronary-syndrome"}
    assert all(outcome.partially_matched for outcome in assessment.near_misses)
    first = assessment.questions[0]
    assert first.level is UrgencyLevel.EMERGENCY and first.rule_ids
    assert "could not be ruled out" in assessment.summary()


def test_nothing_recorded_engages_no_rule_and_says_so():
    assessment = triage.assess(Presentation())
    assert assessment.near_misses == () and assessment.undecided
    assert assessment.summary() == "No red flag fired; nothing recorded so far engages a rule."


def test_a_complete_normal_history_clears_every_rule_it_can():
    ruleset = get_ruleset()
    assessment = triage.assess(
        Presentation(
            symptoms=frozenset(),
            observations={
                "age_years": 34,
                "age_months": 408,
                "respiratory_rate": 16,
                "spo2": 98,
                "heart_rate": 72,
                "systolic_bp": 118,
                "temperature_c": 36.7,
                "news2_score": 0,
                "capillary_glucose_mmol": 5.2,
                "symptom_duration_hours": 24,
                "onset_to_peak_minutes": 600,
                "gestation_weeks": 0,
            },
            facts=dict.fromkeys(ruleset.facts, False),
            history_is_complete=True,
        ),
        ruleset,
    )
    assert assessment.level is None and assessment.fired == () and assessment.undecided == ()
    assert assessment.summary() == "No red flag fired."


# --- Clinical scenarios through the shipped ruleset -----------------------------------------


@pytest.mark.parametrize(
    ("name", "presentation", "level", "expected"),
    [
        (
            "sepsis",
            Presentation(
                symptoms=frozenset({"high_fever"}),
                observations={"age_years": 64, "news2_score": 6, "temperature_c": 38.9},
                facts={"suspected_infection": True},
            ),
            UrgencyLevel.EMERGENCY,
            "rf-sepsis-suspected",
        ),
        (
            "stroke",
            Presentation(symptoms=frozenset({"face_droop", "slurred_speech"}), facts={"sudden_onset": True}),
            UrgencyLevel.EMERGENCY,
            "rf-stroke-fast",
        ),
        (
            "anaphylaxis",
            Presentation(symptoms=frozenset({"lip_or_tongue_swelling", "breathlessness"})),
            UrgencyLevel.EMERGENCY,
            "rf-anaphylaxis",
        ),
        (
            "fever in a six-week-old",
            Presentation(observations={"age_months": 1.5, "age_years": 0.125, "temperature_c": 38.4}),
            UrgencyLevel.EMERGENCY,
            "rf-infant-fever",
        ),
        (
            "ketoacidosis",
            Presentation(
                symptoms=frozenset({"vomiting", "abdominal_pain"}),
                observations={"capillary_glucose_mmol": 24.0, "age_years": 22},
                facts={"known_diabetes": True},
            ),
            UrgencyLevel.EMERGENCY,
            "rf-diabetic-ketoacidosis",
        ),
        (
            "coughing up blood",
            Presentation(symptoms=frozenset({"blood_in_sputum"}), observations={"age_years": 58}),
            UrgencyLevel.URGENT,
            "rf-haemoptysis",
        ),
        (
            "rectal bleeding at 62",
            Presentation(symptoms=frozenset({"bloody_stool"}), observations={"age_years": 62}),
            UrgencyLevel.URGENT,
            "rf-rectal-bleeding-older-adult",
        ),
    ],
)
def test_clinical_scenarios_reach_the_expected_level(name, presentation, level, expected):
    assessment = triage.assess(presentation)
    assert assessment.level is level, f"{name}: {assessment.summary()}"
    assert expected in {outcome.rule.id for outcome in assessment.fired}, name


def test_a_young_child_does_not_trip_the_adult_cancer_rules():
    """Age bounds must hold: an unexplained symptom in a child is not a referral feature."""
    assessment = triage.assess(
        Presentation(
            symptoms=frozenset({"weight_loss", "loss_of_appetite", "bloody_stool"}), observations={"age_years": 4}
        )
    )
    fired = {outcome.rule.id for outcome in assessment.fired}
    assert fired.isdisjoint({"rf-unexplained-weight-loss", "rf-rectal-bleeding-older-adult", "rf-breast-lump"})


# --- Reading a presentation out of the clinical record ---------------------------------------


def _vitals(**values: object) -> VitalSigns:
    defaults: dict[str, object] = {"recorded_at": datetime.now(UTC), "entered_in_error": False}
    return VitalSigns(**{**defaults, **values})


def test_recorded_vitals_become_observations_and_the_stored_news2_is_used_as_it_was():
    vitals = _vitals(respiratory_rate=26, spo2=92, heart_rate=118, systolic_bp=96, temperature_c=38.9, news2_score=9)
    assert triage.observations_from_vitals(vitals) == {
        "respiratory_rate": 26.0,
        "spo2": 92.0,
        "heart_rate": 118.0,
        "systolic_bp": 96.0,
        "temperature_c": 38.9,
        "news2_score": 9.0,
    }


def test_vitals_marked_as_entered_in_error_contribute_nothing():
    vitals = _vitals(spo2=80, consciousness=Consciousness.UNRESPONSIVE, entered_in_error=True)
    assert triage.observations_from_vitals(vitals) == {}
    assert triage.symptoms_from_vitals(vitals) == {}


def test_recording_a_consciousness_level_answers_every_rule_that_reads_it():
    alert = triage.symptoms_from_vitals(_vitals(consciousness=Consciousness.ALERT))
    assert alert == {"unresponsive": False, "coma": False, "new_confusion": False, "altered_sensorium": False}
    confused = triage.symptoms_from_vitals(_vitals(consciousness=Consciousness.NEW_CONFUSION))
    assert confused["new_confusion"] and confused["altered_sensorium"] and not confused["unresponsive"]


def test_a_presentation_from_the_record_treats_the_symptom_history_as_incomplete():
    presentation = triage.presentation_from_record(
        _vitals(spo2=97, consciousness=Consciousness.ALERT), age_years=70, symptoms={"chest_pain": True}
    )
    assert presentation.history_is_complete is False
    assert presentation.symptoms == frozenset({"chest_pain"})
    assert presentation.observations["age_years"] == 70 and presentation.observations["age_months"] == 840
    # Nobody asked about sweating, so the rule that needs it stays undecided.
    assert presentation.symptom("sweating") is Truth.UNKNOWN


def test_a_recorded_symptom_overrides_one_derived_from_the_vitals():
    presentation = triage.presentation_from_record(
        _vitals(consciousness=Consciousness.ALERT), age_years=80, symptoms={"new_confusion": True}
    )
    assert presentation.symptom("new_confusion") is Truth.TRUE
    assert presentation.symptom("unresponsive") is Truth.FALSE


def test_an_unresponsive_patient_is_an_emergency_from_the_vitals_alone():
    assessment = triage.assess(
        triage.presentation_from_record(_vitals(consciousness=Consciousness.UNRESPONSIVE), age_years=44)
    )
    assert assessment.level is UrgencyLevel.EMERGENCY
    assert "rf-unresponsive" in {outcome.rule.id for outcome in assessment.fired}


def test_the_classifier_is_told_its_own_column_names_and_nothing_else():
    """The rules and the classifier speak different vocabularies; `dataset_column` is the only tie
    between them, and a symptom with no column is dropped rather than passed through as a name the
    model has never seen — which would silently become a column of zeros."""
    mapped = triage.model_symptoms(["chest_pain", "non_blanching_rash", "not_a_symptom"])

    assert "chest_pain" in mapped.columns
    assert "non_blanching_rash" in mapped.unmapped, "a red flag the dataset never asks about"
    assert "not_a_symptom" in mapped.unmapped
    assert set(mapped.columns).isdisjoint(mapped.unmapped)

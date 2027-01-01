"""The condition-urgency map, the vignettes, the fusion rule and the E1 harness."""

import pytest

from app.core.config import get_settings
from app.ml import e1
from app.ml.bundle import Candidate
from app.ml.dataset import load_dataset
from app.ml.vignettes import VignetteError, get_vignettes, parse_vignettes
from app.models.assessment import UrgencyLevel
from app.services import triage_pipeline
from app.services.condition_urgency import ConditionUrgencyError, get_urgency_map, parse_urgency_map
from app.services.triage_pipeline import PipelineConfig, run
from app.services.triage_rules import Presentation, get_ruleset


class StubRanker:
    """A ranker that returns whatever the test says, so the fusion rule is tested on its own."""

    def __init__(self, *candidates: tuple[str, float]) -> None:
        self._candidates = candidates

    def top(self, symptoms: list[str], k: int = 5) -> tuple[Candidate, ...]:
        return tuple(
            Candidate(label=label, probability=probability, rank=rank)
            for rank, (label, probability) in enumerate(self._candidates[:k], start=1)
        )


ALONE = PipelineConfig("model-only", "the model on its own", use_rules=False)
HYBRID = PipelineConfig("hybrid", "rules then the model")
# Something for the classifier to read. The StubRanker ignores it, but the pipeline will not call
# a classifier with nothing to classify, so a fusion-rule test has to give it something.
SOMETHING = Presentation(symptoms=frozenset({"cough"}))


# --- The condition urgency map ----------------------------------------------------------


def test_the_map_covers_every_dataset_label_exactly_once():
    """A label with no urgency cannot raise the level, so a gap would silently under-triage."""
    urgency = get_urgency_map()
    labels = set(load_dataset(get_settings().SYMPTOM_DATA_DIR).labels)
    assert set(urgency.conditions) == labels
    assert len(urgency) == 41


def test_every_condition_says_why_and_the_dataset_spelling_is_kept():
    urgency = get_urgency_map()
    for entry in urgency.conditions.values():
        assert entry.note.endswith(".")
    # The dataset's own quirks, kept so the labels still match the model's classes.
    assert urgency.urgency_of("Diabetes ") is UrgencyLevel.SOON
    assert urgency.urgency_of("Diabetes") is None
    assert urgency.urgency_of("Peptic ulcer diseae") is UrgencyLevel.URGENT


def test_the_most_urgent_conditions_are_the_time_critical_ones():
    urgency = get_urgency_map()
    emergencies = {label for label, entry in urgency.conditions.items() if entry.urgency is UrgencyLevel.EMERGENCY}
    assert emergencies == {"Heart attack", "Paralysis (brain hemorrhage)", "Hypoglycemia"}


@pytest.mark.parametrize(
    ("document", "problem"),
    [
        ({"version": "v", "notice": "n", "conditions": [{"label": "A", "urgency": "later", "note": "x."}]},
         "urgency must be one of"),
        ({"version": "v", "notice": "n", "conditions": [{"label": "A", "urgency": "soon"}]},
         "note must say why"),
        ({"version": "v", "notice": "n", "conditions": [{"label": "A", "urgency": "soon", "note": "x."},
                                                        {"label": "A", "urgency": "urgent", "note": "y."}]},
         "is listed twice"),
        ({"version": "", "notice": "n", "conditions": [{"label": "A", "urgency": "soon", "note": "x."}]},
         "version must be a non-empty string"),
    ],
)  # fmt: skip
def test_the_urgency_map_refuses_a_broken_file(document, problem):
    with pytest.raises(ConditionUrgencyError, match=problem):
        parse_urgency_map(document)


# --- The vignettes ----------------------------------------------------------------------


def test_the_shipped_vignettes_cover_every_urgency_band():
    vignettes = get_vignettes()
    counts = {level.value: count for level, count in vignettes.by_level().items()}
    assert len(vignettes) >= 40
    assert all(counts[level.value] >= 4 for level in UrgencyLevel)
    for vignette in vignettes.vignettes:
        assert vignette.narrative and vignette.rationale.endswith(".")
        assert vignette.age_years is None or 0 <= vignette.age_years <= 130


def test_a_vignette_becomes_a_presentation_with_age_as_a_measurement():
    vignette = get_vignettes().get("v-acute-coronary-syndrome")
    presentation = vignette.presentation()
    assert presentation.observations["age_years"] == 58
    assert presentation.observations["age_months"] == 58 * 12
    assert "chest_pain" in presentation.symptoms
    assert presentation.history_is_complete is False


def test_a_vignette_that_gives_its_own_age_in_months_keeps_it():
    """The seven-week-old: months matter, and a year expressed as 0.13 would round away the case."""
    presentation = get_vignettes().get("v-infant-fever").presentation()
    assert presentation.observations["age_months"] == 1.6


def _vignette_document(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "v-x",
        "title": "T",
        "narrative": "N.",
        "reference_level": "urgent",
        "rationale": "R.",
        "symptoms": ["cough"],
    }
    return {"version": "v", "notice": "n.", "vignettes": [{**base, **overrides}]}


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"symptoms": ["wheeze"]}, "is in neither the rule vocabulary nor the dataset columns"),
        ({"reference_level": "later"}, "reference_level must be one of"),
        ({"symptoms": ["cough"], "denied": ["cough"]}, "are both present and denied"),
        ({"facts": {"unknown_fact": True}}, "is not a fact the rules know"),
        ({"observations": {"spo2": 5}}, "outside its plausible range"),
        ({"observations": {"nonsense": 5}}, "is not a measurement the rules know"),
        ({"expected_conditions": ["Not A Condition"]}, "is not one of the dataset's class labels"),
        ({"age_years": -3}, "age_years must be a non-negative number"),
    ],
)
def test_a_broken_vignette_is_refused(overrides, problem):
    with pytest.raises(VignetteError, match=problem):
        parse_vignettes(
            _vignette_document(**overrides),
            ruleset=get_ruleset(),
            dataset_columns=["cough"],
            known_conditions=["Common Cold"],
        )


def test_two_vignettes_cannot_share_an_id():
    document = _vignette_document()
    assert isinstance(document["vignettes"], list)
    document["vignettes"] = [document["vignettes"][0], dict(document["vignettes"][0])]
    with pytest.raises(VignetteError, match="id is used twice"):
        parse_vignettes(document, ruleset=get_ruleset(), dataset_columns=["cough"])


def test_the_set_records_which_vocabulary_each_symptom_belongs_to():
    """One system sees part of a case and another sees the rest; the set says which part."""
    vignettes = get_vignettes()
    assert "face_droop" in vignettes.rules_only
    assert "acidity" in vignettes.dataset_only
    assert set(vignettes.rules_only).isdisjoint(vignettes.dataset_only)


# --- The fusion rule ----------------------------------------------------------------------


def test_a_red_flag_that_fires_decides_the_level_whatever_the_model_says():
    presentation = Presentation(symptoms=frozenset({"non_blanching_rash"}), observations={"age_years": 6})
    result = run(presentation, HYBRID, StubRanker(("Acne", 0.99)))
    assert result.level is UrgencyLevel.EMERGENCY and result.decided_by == "red_flag"
    assert result.differential == ()  # the model is never asked


def test_the_differential_is_led_by_the_worst_thing_it_could_be():
    """A likely cold beside a possible heart attack is still a possible heart attack."""
    result = run(SOMETHING, ALONE, StubRanker(("Common Cold", 0.80), ("Heart attack", 0.15)))
    assert result.level is UrgencyLevel.EMERGENCY and result.decided_by == "model"
    assert [candidate.label for candidate, _ in result.differential] == ["Common Cold", "Heart attack"]


def test_a_candidate_below_the_inclusion_threshold_does_not_raise_the_level():
    result = run(SOMETHING, ALONE, StubRanker(("Common Cold", 0.95), ("Heart attack", 0.05)))
    assert result.level is UrgencyLevel.ROUTINE
    assert [candidate.label for candidate, _ in result.differential] == ["Common Cold"]


def test_abstention_is_not_reassurance():
    result = run(SOMETHING, ALONE, StubRanker())
    assert result.abstained and result.level is UrgencyLevel.SOON
    assert result.decided_by == "abstention"
    assert "needs to be seen" in result.summary()


def test_a_classifier_with_nothing_to_classify_is_never_asked():
    """An all-zero feature vector is not a presentation, and the trained classifier does not
    abstain when given one: it names whichever class wins on zeros and calls it certain. That
    would be read as a differential, so the call is not made and the answer is an abstention."""
    called: list[list[str]] = []

    class Watching(StubRanker):
        def top(self, symptoms, k=5):
            called.append(symptoms)
            return super().top(symptoms, k)

    result = run(Presentation(observations={"heart_rate": 70}), ALONE, Watching(("Common Cold", 1.0)))

    assert called == []
    assert result.abstained and result.level is UrgencyLevel.SOON
    assert result.decided_by == "abstention"


def test_a_condition_the_urgency_map_does_not_know_cannot_raise_the_level():
    result = run(SOMETHING, ALONE, StubRanker(("Something Else", 0.99)))
    assert result.unmapped_conditions == ("Something Else",)
    assert result.abstained and result.level is UrgencyLevel.SOON


def test_the_rules_alone_let_everything_they_do_not_catch_fall_through():
    result = run(Presentation(symptoms=frozenset({"cough"})), PipelineConfig("r", "d", use_model=False))
    assert result.level is UrgencyLevel.ROUTINE and result.decided_by == "default"


def test_the_safety_net_puts_a_floor_under_an_unanswered_emergency_rule():
    presentation = Presentation(symptoms=frozenset({"chest_pain"}), observations={"age_years": 55})
    netted = PipelineConfig("net", "d", safety_net=True)
    with_net = run(presentation, netted, StubRanker(("Common Cold", 0.99)))
    without = run(presentation, HYBRID, StubRanker(("Common Cold", 0.99)))
    assert with_net.level is UrgencyLevel.URGENT and with_net.safety_netted
    assert without.level is UrgencyLevel.ROUTINE and not without.safety_netted
    assert "unanswered" in with_net.summary()


def test_the_safety_net_never_lowers_what_the_model_raised():
    presentation = Presentation(symptoms=frozenset({"chest_pain"}), observations={"age_years": 55})
    netted = PipelineConfig("net", "d", safety_net=True)
    result = run(presentation, netted, StubRanker(("Heart attack", 0.99)))
    assert result.level is UrgencyLevel.EMERGENCY and result.decided_by == "model"


def test_the_application_default_runs_the_rules_and_the_model():
    assert triage_pipeline.DEFAULT.use_rules and triage_pipeline.DEFAULT.use_model
    assert not triage_pipeline.DEFAULT.safety_net


# --- The experiment -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def experiment():
    from app.ml.artifacts import disease_labels, load_model

    baseline = e1.BaselineRanker(load_model(), disease_labels())
    stub = StubRanker(("Common Cold", 0.9))
    arms = (
        (PipelineConfig("rules", "rules alone", use_model=False), "none"),
        (PipelineConfig("baseline", "the published SVC", use_rules=False), "baseline"),
        (PipelineConfig("hybrid", "rules then a stub"), "stub"),
    )
    return e1.run_experiment(get_vignettes(), arms, {"baseline": baseline, "stub": stub})


def test_the_baseline_ranker_gives_exactly_one_certain_answer():
    from app.ml.artifacts import disease_labels, load_model

    ranker = e1.BaselineRanker(load_model(), disease_labels())
    top = ranker.top(["itching", "skin_rash", "nodal_skin_eruptions"], 5)
    assert len(top) == 1 and top[0].probability == 1.0
    assert top[0].label in set(disease_labels())


def test_the_rules_alone_never_under_triage_an_emergency(experiment):
    """The claim the whole safety layer rests on, measured over every vignette."""
    rules = next(arm for arm in experiment.arms if arm.name == "rules")
    assert rules.emergency_recall == 1.0
    assert rules.critical_under_triage == 0.0


def test_no_model_however_wrong_can_under_triage_an_emergency_in_the_hybrid(experiment):
    """The stub answers "Common Cold" to every vignette; the rules still catch every emergency.

    Running the arm with a deliberately useless model is a stronger check than running it with a
    good one: it shows the guarantee comes from the structure, not from the model being right.
    """
    hybrid = next(arm for arm in experiment.arms if arm.name == "hybrid")
    assert hybrid.emergency_recall == 1.0 and hybrid.critical_under_triage == 0.0
    baseline = next(arm for arm in experiment.arms if arm.name == "baseline")
    assert baseline.emergency_recall < 1.0 and baseline.critical_under_triage > 0.0


def test_under_and_over_triage_are_counted_by_direction(experiment):
    for arm in experiment.arms:
        assert arm.exact + arm.under_triage + arm.over_triage == pytest.approx(1.0)
        assert arm.count == len(get_vignettes())
        assert sum(breakdown.count for breakdown in arm.by_reference()) == arm.count


def test_diagnosis_is_scored_per_ranker_over_the_expressible_vignettes(experiment):
    expressible = sum(1 for vignette in get_vignettes().vignettes if vignette.expected_conditions)
    assert {result.ranker for result in experiment.diagnosis} == {"baseline", "stub"}
    for result in experiment.diagnosis:
        assert result.scored == expressible
        assert 0.0 <= result.top1 <= result.top3 <= 1.0
    stub = next(result for result in experiment.diagnosis if result.ranker == "stub")
    # The stub only ever answers "Common Cold", so it hits that vignette and misses the rest.
    assert stub.top1 < 1.0 and len(stub.missed) == expressible - 1
    assert "v-common-cold" not in stub.missed


def test_the_report_serialises_and_tabulates(experiment):
    import json

    document = json.loads(json.dumps(experiment.as_dict()))
    assert document["experiment"] == "E1"
    assert len(document["arms"]) == 3 and document["vignettes"]["count"] == len(get_vignettes())
    table = experiment.table()
    assert "critical under" in table and "hybrid" in table


def test_an_arm_asking_for_a_ranker_nobody_supplied_is_refused():
    arms = ((PipelineConfig("x", "d"), "missing"),)
    with pytest.raises(KeyError, match="No ranker named"):
        e1.run_experiment(get_vignettes(), arms, {})


def test_the_shipped_arms_cover_both_models_and_both_hybrids():
    names = {config.name for config, _ in e1.e1_arms()}
    assert names == {"baseline", "model", "rules", "hybrid", "hybrid+safety_net"}
    rankers = {ranker for _, ranker in e1.e1_arms()}
    assert rankers == {"baseline", "model", "none"}

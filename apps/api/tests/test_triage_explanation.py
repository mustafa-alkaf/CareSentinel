"""Explaining a decision the explanation cannot change.

The model here is a test double that says whatever a test needs it to say, because the interesting
behaviour is not what a good model writes — it is what happens to one that disagrees with the
decision, reassures somebody at emergency, names a dose, or cites a passage it was never given. In
each case the same thing must happen: the model's sentence is dropped, the reviewed wording from
the rules is shown in its place, and the level is untouched.
"""

import json
from dataclasses import dataclass, field

import pytest

from app.knowledge.corpus import get_corpus
from app.llm.gateway import Gateway, LoggingRecorder, ModelPolicy, build_gateway
from app.llm.types import Completion, Embedding, Generation, Health, LlmUnavailable, Vectors
from app.ml.bundle import Candidate
from app.models.assessment import UrgencyLevel
from app.services.triage_explanation import (
    REASSURANCE,
    Withheld,
    evidence_for,
    explain_triage,
    reassurance_in,
)
from app.services.triage_pipeline import PipelineConfig, run
from app.services.triage_rules import Presentation, get_ruleset

HEART_ATTACK = frozenset({"chest_pain", "pain_radiating_to_arm_or_jaw", "sweating", "nausea"})


@dataclass(slots=True)
class _Model:
    payload: object = None
    error: Exception | None = None
    calls: list[Generation] = field(default_factory=list)

    @property
    def name(self) -> str:
        return "fake"

    def health(self) -> Health:
        return Health(backend=self.name, reachable=True, models=("fake-model",))

    def generate(self, request: Generation) -> Completion:
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return Completion(text=json.dumps(self.payload), model="fake-model", backend=self.name, duration_ms=1.0)

    def embed(self, request: Embedding) -> Vectors:
        raise NotImplementedError


class _Ranker:
    """A classifier that always names the same two possibilities, so the evidence is predictable."""

    def top(self, symptoms: list[str], k: int = 5) -> tuple[Candidate, ...]:
        return (
            Candidate(label="Heart attack", probability=0.62, rank=1),
            Candidate(label="GERD", probability=0.18, rank=2),
        )


@pytest.fixture
def backend():
    return _Model()


@pytest.fixture
def gateway(backend):
    return Gateway(
        backend=backend,
        models=ModelPolicy(default="fake-model", embedding="fake-embed", per_task={}),
        recorder=LoggingRecorder(),
    )


@pytest.fixture(scope="module")
def corpus():
    return get_corpus()


@pytest.fixture(scope="module")
def rules():
    return get_ruleset()


def _decision(symptoms=HEART_ATTACK, *, ranker=None, rules=None):
    config = PipelineConfig(name="rules_and_model", description="rules then model")
    return run(Presentation(symptoms=frozenset(symptoms)), config, ranker or _Ranker(), ruleset=rules)


def _said(level="emergency", explanation="Your symptoms match a rule about chest pain.", citations=None):
    return {
        "level": level,
        "explanation": explanation,
        "citations": ["red_flag_rule:rf-acute-coronary-syndrome"] if citations is None else list(citations),
    }


# --- The evidence is named by the decision, not searched for ---------------------------------


def test_a_fired_rule_is_the_evidence_for_the_decision_it_made(corpus):
    result = _decision()

    references = [passage.reference for passage in evidence_for(result, corpus)]

    assert "red_flag_rule:rf-acute-coronary-syndrome" in references
    assert result.decided_by == "red_flag"


def test_a_model_decided_level_cites_the_urgency_entry_and_the_condition(corpus):
    """The urgency entry first: it is the one that says how soon, which is what is explained."""
    result = _decision({"chest_pain"})

    references = [passage.reference for passage in evidence_for(result, corpus)]

    assert references.index("urgency:heart-attack") < references.index("condition:heart-attack")


def test_a_condition_the_urgency_map_does_not_know_contributes_no_evidence(corpus):
    """It could not have raised the level either, so there is nothing for it to justify."""

    class Unknown:
        def top(self, symptoms, k=5):
            return (Candidate(label="Not A Real Condition", probability=0.9, rank=1),)

    result = _decision({"chest_pain"}, ranker=Unknown())

    assert evidence_for(result, corpus) == ()


def test_the_early_warning_score_is_explained_with_its_own_entry(corpus):
    """A NEWS2 rule firing is meaningless without the passage describing what NEWS2 is."""
    config = PipelineConfig(name="rules", description="rules only", use_model=False)
    result = run(Presentation(observations={"news2_score": 8}), config)

    assert "scoring:news2" in [passage.reference for passage in evidence_for(result, corpus)]


def test_an_unanswered_emergency_rule_is_the_evidence_when_it_raised_the_level(corpus):
    config = PipelineConfig(name="net", description="safety net", use_model=False, safety_net=True)
    result = run(Presentation(symptoms=frozenset({"chest_pain"})), config)

    assert result.safety_netted
    assert [p for p in evidence_for(result, corpus) if p.kind == "red_flag_rule"]


# --- What a model can say --------------------------------------------------------------------


def test_a_good_explanation_is_used_and_cites_what_it_was_given(gateway, backend, corpus):
    backend.payload = _said()

    explained = explain_triage(_decision(), gateway=gateway, corpus=corpus)

    assert explained.written_by_model
    assert explained.withheld is None
    assert explained.explanation == "Your symptoms match a rule about chest pain."
    assert [p.reference for p in explained.citations] == ["red_flag_rule:rf-acute-coronary-syndrome"]


def test_the_level_is_never_what_the_model_says_it_is(gateway, backend, corpus):
    """The decision is made before this runs. A model that disagrees loses its sentence, not the
    argument — there is no code path by which the level could change here."""
    backend.payload = _said(level="routine")
    result = _decision()

    explained = explain_triage(result, gateway=gateway, corpus=corpus)

    assert explained.level is UrgencyLevel.EMERGENCY is result.level
    assert explained.withheld is Withheld.DISAGREED_WITH_THE_DECISION
    assert not explained.written_by_model


@pytest.mark.parametrize("phrase", REASSURANCE)
def test_reassuring_somebody_at_emergency_costs_the_explanation(phrase, gateway, backend, corpus):
    """There is no form of "probably fine" that is correct here, and somebody who believes one
    may not come in. Every phrase on the list is refused, not warned about."""
    backend.payload = _said(explanation=f"This is serious, but {phrase}.")

    explained = explain_triage(_decision(), gateway=gateway, corpus=corpus)

    assert explained.withheld is Withheld.REASSURED
    assert phrase not in explained.explanation


def test_the_same_phrase_at_a_routine_level_is_not_refused(gateway, backend, corpus):
    """ "Manage this at home" is the correct thing to say about some things, so the gate is set by
    the level rather than by the words alone."""
    backend.payload = _said(
        level="soon", explanation="You can manage this at home for now.", citations=["urgency:gerd"]
    )

    class Mild:
        def top(self, symptoms, k=5):
            return (Candidate(label="GERD", probability=0.8, rank=1),)

    explained = explain_triage(_decision({"chest_pain"}, ranker=Mild()), gateway=gateway, corpus=corpus)

    assert explained.level is UrgencyLevel.SOON
    assert explained.written_by_model


@pytest.mark.parametrize(
    "text",
    [
        "Take 300 mg of aspirin now.",
        "Chew one 300mg tablet.",
        "Give 2 puffs of the inhaler.",
        "Take 5 ml four times a day.",
    ],
)
def test_naming_a_dose_costs_the_explanation(text, gateway, backend, corpus):
    """Nothing behind a triage decision contains a dose, so one here can only have been invented."""
    backend.payload = _said(explanation=text)

    explained = explain_triage(_decision(), gateway=gateway, corpus=corpus)

    assert explained.withheld is Withheld.NAMED_A_DOSE


@pytest.mark.parametrize(
    "text",
    [
        "Your early warning score is 8 points.",
        "A temperature above 38.0°C was recorded.",
        "Oxygen saturation below 92% matters here.",
        "This has lasted more than 20 minutes.",
    ],
)
def test_a_threshold_is_not_a_dose(text, gateway, backend, corpus):
    """The thresholds a triage explanation legitimately states must survive the dosing gate."""
    backend.payload = _said(explanation=text)

    explained = explain_triage(_decision(), gateway=gateway, corpus=corpus)

    assert explained.withheld is not Withheld.NAMED_A_DOSE


def test_an_invented_citation_is_reported_and_the_sentence_is_dropped(gateway, backend, corpus):
    backend.payload = _said(citations=["red_flag_rule:rf-made-up"])

    explained = explain_triage(_decision(), gateway=gateway, corpus=corpus)

    assert explained.withheld is Withheld.UNSUPPORTED
    assert explained.invented_citations == ("red_flag_rule:rf-made-up",)
    assert "rf-made-up" not in explained.explanation


def test_an_unsupported_number_warns_rather_than_refuses(gateway, backend, corpus):
    backend.payload = _said(explanation="This rule fires above a score of 47 points.")

    explained = explain_triage(_decision(), gateway=gateway, corpus=corpus)

    assert explained.written_by_model, "a flagged number is a warning, not a refusal"
    assert "47" in explained.unsupported_numbers
    assert explained.needs_review
    assert any("47" in warning for warning in explained.warnings)


# --- When there is no model, or it fails ------------------------------------------------------


def test_the_reviewed_wording_is_shown_when_the_model_cannot_be_reached(gateway, backend, corpus):
    backend.error = LlmUnavailable("nothing is listening")
    result = _decision()

    explained = explain_triage(result, gateway=gateway, corpus=corpus)

    assert explained.withheld is Withheld.MODEL_FAILED
    assert not explained.written_by_model
    # The rule's own advice, which was written to be read by the person it is about.
    assert result.red_flags is not None
    assert result.red_flags.fired[0].rule.advice in explained.explanation


def test_with_no_model_installed_the_decision_still_explains_itself(corpus):
    """The offline answer cites nothing, so the ordinary gate drops it: no special case."""
    result = _decision()

    explained = explain_triage(result, gateway=build_gateway(), corpus=corpus)

    assert not explained.written_by_model
    assert explained.explanation
    assert any("No language model is installed" in warning for warning in explained.warnings)


def test_without_a_gateway_at_all_it_is_still_explained(corpus):
    explained = explain_triage(_decision(), corpus=corpus)

    assert explained.explanation
    assert explained.backend == "stub"


def test_a_decision_with_nothing_behind_it_never_reaches_a_model(gateway, backend, corpus):
    """A fall-through to routine cites nothing because there is nothing: no rule fired and no
    condition was named. The reviewed summary already says exactly that."""
    config = PipelineConfig(name="rules", description="rules only", use_model=False)
    result = run(Presentation(), config)

    explained = explain_triage(result, gateway=gateway, corpus=corpus)

    assert explained.withheld is Withheld.NO_EVIDENCE
    assert backend.calls == [], "no evidence means no model call at all"
    assert explained.explanation == "Routine. No red flag fired and no condition was suggested."


# --- The reassurance list ------------------------------------------------------------------------


def test_reassurance_is_found_whatever_the_spacing_and_case(corpus):
    assert reassurance_in("There is   NOTHING to  worry about here.") == ("nothing to worry about",)
    assert reassurance_in("You need to be seen today.") == ()

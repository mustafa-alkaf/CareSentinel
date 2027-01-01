"""The combined condition knowledge base, and the ranking that replaced the classifier.

These tests exist because of a specific failure. The previous model, 93% accurate on its own
benchmark, answered **AIDS** for a fever and diagnosed haemorrhoids from an empty symptom list. The
cases below are that complaint turned into assertions, plus the two bugs found while fixing it —
both of which flattened the differential until something absurd could win.
"""

import json
from pathlib import Path

import pytest

from app.ml.condition_kb import (
    MINIMUM_FINDINGS,
    UNLISTED_LIKELIHOOD_ESTIMATED,
    UNLISTED_LIKELIHOOD_PROFILES,
    Condition,
    Finding,
    KnowledgeBase,
    get_knowledge_base,
    rank,
)

REPO = Path(__file__).resolve().parents[3]
KB_DIR = REPO / "data" / "conditions"


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return get_knowledge_base()


def names(ranking) -> list[str]:
    return [candidate.condition.name for candidate in ranking.candidates]


# --- The complaint, as tests -------------------------------------------------------------------


def test_nothing_at_all_is_not_a_diagnosis(kb):
    """It used to answer "Dimorphic hemmorhoids(piles)" with probability 1.0."""
    answer = rank([], knowledge_base=kb)
    assert answer.candidates == ()
    assert not answer.enough_information
    assert "nothing to reason from" in answer.reason


def test_one_symptom_is_not_a_diagnosis(kb):
    """It used to answer AIDS for a fever, at 0.887."""
    answer = rank(["fever"], knowledge_base=kb)
    assert answer.candidates == ()
    assert not answer.enough_information
    assert "One symptom" in answer.reason


def test_refusing_to_answer_comes_with_something_to_ask(kb):
    """A refusal that offers nothing is a dead end, which is why the interview exists."""
    answer = rank(["fever"], knowledge_base=kb)
    asked = [finding.id for finding in answer.ask_about]
    assert len(asked) >= 3
    assert "fever" not in asked  # Already answered.
    assert all(kb.findings[finding].canonical for finding in asked)


def test_a_fever_with_a_cough_is_a_respiratory_infection(kb):
    answer = rank(["fever", "cough"], knowledge_base=kb)
    assert answer.enough_information
    top = names(answer)[:4]
    assert "URTI" in top
    assert not {"AIDS", "Fungal infection", "Dimorphic hemmorhoids(piles)"} & set(top)


def test_adding_a_sore_throat_sharpens_it(kb):
    answer = rank(["fever", "cough", "sore_throat"], knowledge_base=kb)
    assert names(answer)[0] == "URTI"
    assert answer.candidates[0].probability > rank(["fever", "cough"], knowledge_base=kb).candidates[0].probability


def test_coughing_blood_raises_the_things_it_should(kb):
    """Haemoptysis with chest pain and breathlessness: TB, pulmonary embolism, lung cancer."""
    top = set(names(rank(["chest_pain", "breathlessness", "coughing_blood"], knowledge_base=kb))[:3])
    assert {"Tuberculosis", "Pulmonary embolism", "Pulmonary neoplasm"} == top


def test_thirst_weight_loss_and_fatigue_are_endocrine(kb):
    top = names(rank(["excessive_hunger_or_thirst", "weight_loss", "fatigue"], knowledge_base=kb))[:2]
    assert set(top) == {"Diabetes", "Hyperthyroidism"}


def test_an_itchy_rash_is_dermatological(kb):
    top = names(rank(["itching", "skin_lesion"], knowledge_base=kb))[:3]
    assert {"Chicken pox", "Drug Reaction", "Fungal infection"} == set(top)


def test_more_findings_move_the_answer_further_from_the_prior(kb):
    few = rank(["fever", "cough"], knowledge_base=kb)
    many = rank(["fever", "cough", "sore_throat", "nasal_congestion"], knowledge_base=kb)
    assert many.divergence > few.divergence


# --- The two bugs found while fixing it -----------------------------------------------------


def test_an_unlisted_finding_is_not_shrunk_towards_a_coin_flip():
    """The first bug: shrinkage was applied to the *floor*, not only to observed likelihoods.

    A condition described by five profiles then scored 0.225 for a finding it has nothing to do
    with, which flattened every differential until a fever alone could carry AIDS to the top —
    the original bug wearing a different hat.
    """
    condition = Condition(
        id="x",
        name="X",
        icd10=None,
        severity=None,
        sources=("symptom-disease",),
        prevalence=None,
        prevalence_source="none",
        likelihoods={"fever": 1.0},
        profiles=5,
    )
    assert condition.likelihood("urinary_symptoms") == UNLISTED_LIKELIHOOD_PROFILES
    assert condition.likelihood("fever") < 1.0  # observed, so shrunk
    assert condition.likelihood("fever") > 0.6


def test_absence_is_weaker_evidence_when_it_rests_on_a_handful_of_profiles():
    """The second bug: one floor for both halves.

    Under 1% is what absence means for a condition estimated from tens of thousands of patients.
    "Those five profiles did not mention it" is what it means for the other half, and scoring the
    two the same deleted correct answers: urinary tract infection lists urinary symptoms and
    nothing else, so a urinary complaint *with a fever* was penalised for the fever.
    """
    assert UNLISTED_LIKELIHOOD_PROFILES > UNLISTED_LIKELIHOOD_ESTIMATED * 10

    estimated = Condition(
        id="e",
        name="E",
        icd10="J00",
        severity=1,
        sources=("ddxplus",),
        prevalence=0.01,
        prevalence_source="ddxplus-sampling",
        likelihoods={"cough": 0.8},
        profiles=None,
    )
    profiled = Condition(
        id="p",
        name="P",
        icd10=None,
        severity=None,
        sources=("symptom-disease",),
        prevalence=None,
        prevalence_source="none",
        likelihoods={"cough": 0.8},
        profiles=5,
    )
    assert profiled.likelihood("fever") > estimated.likelihood("fever")


# --- How the prior is assembled --------------------------------------------------------------


def test_inpatient_diagnosis_counts_are_never_used_as_a_prior(kb):
    """Columbia counts comorbidities in discharge summaries, which is the wrong quantity.

    Most admitted patients have hypertension; few were admitted because of it. Used as a prior it
    made hypertension the leading explanation for a headache with a fever and a stiff neck.
    """
    assert all(condition.prevalence_source != "columbia-inpatient" for condition in kb.conditions)
    biggest = sorted(kb.priors().items(), key=lambda pair: -pair[1])[:5]
    assert "hypertension" not in dict(biggest)


def test_a_condition_with_no_frequency_source_is_kept_rather_than_dropped(kb):
    """Dropping it would delete it from every differential in silence."""
    priors = kb.priors()
    unsourced = [c for c in kb.conditions if c.prevalence_source == "none"]
    assert unsourced
    assert all(priors[c.id] > 0 for c in unsourced)


def test_the_priors_are_a_distribution(kb):
    assert sum(kb.priors().values()) == pytest.approx(1.0)


def test_the_posterior_is_a_distribution(kb):
    answer = rank(["fever", "cough"], knowledge_base=kb)
    assert answer.candidates
    assert all(0.0 <= candidate.probability <= 1.0 for candidate in answer.candidates)
    assert [c.rank for c in answer.candidates] == list(range(1, len(answer.candidates) + 1))


# --- Saying what it did and did not understand -------------------------------------------------


def test_a_finding_it_does_not_know_is_reported_rather_than_ignored(kb):
    answer = rank(["fever", "cough", "levitation"], knowledge_base=kb)
    assert answer.findings_unknown == ("levitation",)
    assert "fever" in answer.findings_used


def test_silence_is_not_a_denial(kb):
    """A patient never asked about chest pain has not told you they have none."""
    quiet = rank(["fever", "cough"], knowledge_base=kb)
    denied = rank(["fever", "cough"], absent=["chest_pain", "breathlessness"], knowledge_base=kb)
    assert quiet.candidates[0].probability != denied.candidates[0].probability


def test_each_candidate_says_which_findings_argued_for_it(kb):
    answer = rank(["fever", "cough", "sore_throat"], knowledge_base=kb)
    top = answer.candidates[0]
    assert top.supported_by
    assert set(top.supported_by) <= set(answer.findings_used)


def test_the_threshold_for_answering_at_all_is_a_stated_number():
    assert MINIMUM_FINDINGS >= 2


# --- The committed knowledge base itself -----------------------------------------------------


def test_the_knowledge_base_combines_all_three_sources(kb):
    sources = {source for condition in kb.conditions for source in condition.sources}
    assert {"ddxplus", "symptom-disease", "columbia"} <= sources
    assert len(kb.conditions) > 80


def test_every_condition_says_where_its_frequency_came_from(kb):
    assert all(condition.prevalence_source for condition in kb.conditions)
    assert all((condition.prevalence is None) == (condition.prevalence_source == "none") for condition in kb.conditions)


def test_the_ddxplus_half_carries_icd10_codes(kb):
    coded = [c for c in kb.conditions if "ddxplus" in c.sources]
    assert len(coded) >= 45
    assert all(c.icd10 for c in coded)


def test_the_canonical_findings_are_answerable_by_both_halves(kb):
    """A finding only one source knows cannot make the two halves compete, which is the point."""
    canonical = kb.canonical_findings()
    assert len(canonical) > 40
    both = [f for f in canonical if f.assembled_from.get("ddxplus") and f.assembled_from.get("symptom_disease")]
    assert len(both) > 30


def test_the_provenance_file_records_every_input_and_its_checksum():
    sources = json.loads((KB_DIR / "sources.json").read_text())
    assert len(sources["sources"]) == 3
    assert all(entry.get("licence") for entry in sources["sources"])
    assert all(entry["sha256"] for entry in sources["inputs"])
    assert sources["report"]["built_from"]["ddxplus_patients"] > 1_000_000


def test_the_crosswalk_admits_that_nobody_has_reviewed_it():
    crosswalk = json.loads((KB_DIR / "crosswalk.json").read_text())
    assert crosswalk["reviewed_by"] == "nobody"
    assert crosswalk["findings"]
    # Every mapping names the evidence it joins, in at least one source.
    for finding, definition in crosswalk["findings"].items():
        assert definition.get("question"), finding
        assert definition.get("ddxplus") or definition.get("symptom_disease"), finding


def test_the_knowledge_base_is_loaded_once(kb):
    assert get_knowledge_base() is kb


def test_a_finding_knows_whether_it_is_canonical():
    assert Finding(id="fever", question="?", kind="binary", source="crosswalk").canonical
    assert not Finding(id="E_91", question="?", kind="binary", source="ddxplus").canonical

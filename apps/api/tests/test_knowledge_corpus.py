"""The knowledge corpus, and the dataset audit that decided what may go into it."""

import csv
import json
import re

import pytest

from app.core.config import get_settings
from app.knowledge.corpus import MAX_PASSAGE_CHARACTERS, Corpus, Passage, as_json, build_corpus, corpus_summary
from app.services.formulary import get_formulary
from app.services.lab_catalogue import get_catalogue
from app.services.triage_rules import get_ruleset
from scripts.audit_dataset_advice import audit_diets, audit_medications

KINDS = {"red_flag_rule", "drug", "drug_class", "interaction", "lab_panel", "condition", "urgency", "scoring"}


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return build_corpus()


# --- What is in it -------------------------------------------------------------------------


def test_the_corpus_covers_every_kind_of_reference_data_the_clinic_runs_on(corpus):
    assert set(corpus.counts) == KINDS
    # One passage per entry, for the sources that are lists of entries.
    assert corpus.counts["red_flag_rule"] == len(get_ruleset().rules)
    assert corpus.counts["drug"] == len(get_formulary().drugs)
    assert corpus.counts["interaction"] == len(get_formulary().rules)
    assert corpus.counts["lab_panel"] == len(get_catalogue().panels)
    assert len(corpus.passages) > 250


def test_every_passage_can_be_traced_back_to_a_file_and_a_version(corpus):
    for passage in corpus.passages:
        assert passage.title and passage.body, passage.reference
        assert passage.path and passage.source_version, passage.reference
        assert passage.reference.count(":") >= 1
        assert passage.path in passage.citation and passage.source_version in passage.citation


def test_a_passage_that_rests_on_published_guidance_names_it(corpus):
    rule = corpus.get("red_flag_rule:rf-news2-high")
    assert rule is not None
    assert "Royal College of Physicians" in rule.origin
    assert "after" in rule.citation
    # The clinic's own reference data is its own authority, and says nothing it cannot support.
    drug = corpus.get("drug:paracetamol")
    assert drug is not None and drug.origin == ""


def test_no_two_passages_can_be_cited_by_the_same_reference(corpus):
    references = [passage.reference for passage in corpus.passages]
    assert len(references) == len(set(references))


def test_a_corpus_with_a_duplicate_reference_is_refused():
    passage = Passage(kind="drug", source_id="x", title="X", body="b", path="p", source_version="v")
    with pytest.raises(ValueError, match="share the reference"):
        Corpus(passages=(passage, passage), components={})


def test_an_empty_corpus_is_refused():
    with pytest.raises(ValueError, match="empty"):
        Corpus(passages=(), components={})


def test_no_passage_is_longer_than_a_model_can_be_shown(corpus):
    assert all(len(passage.text) <= MAX_PASSAGE_CHARACTERS for passage in corpus.passages)


# --- Reproducibility -----------------------------------------------------------------------


def test_building_the_corpus_twice_gives_the_same_version(corpus):
    assert build_corpus().version == corpus.version


def test_the_version_changes_when_any_passage_changes(corpus):
    from dataclasses import replace

    altered = Corpus(
        passages=(replace(corpus.passages[0], body="something else"), *corpus.passages[1:]),
        components=corpus.components,
    )
    assert altered.version != corpus.version


def test_the_version_names_the_files_it_was_built_from(corpus):
    assert get_ruleset().version in corpus.version
    assert set(corpus.components) == {"red-flags", "formulary", "labs", "urgency"}


# --- What each kind says ---------------------------------------------------------------------


def test_a_red_flag_passage_says_when_it_fires_in_words(corpus):
    hypoxia = corpus.get("red_flag_rule:rf-critical-hypoxia")
    assert hypoxia is not None
    assert "fires when" in hypoxia.body
    assert "oxygen saturation" in hypoxia.body.lower()
    assert "at most" in hypoxia.body or "at least" in hypoxia.body
    assert "What to do:" in hypoxia.body


def test_a_rule_with_several_conditions_reads_as_a_sentence(corpus):
    described = [passage for passage in corpus.by_kind("red_flag_rule") if " and " in passage.body]
    assert described, "rules that need two things should say both"


def test_a_drug_passage_carries_its_class_its_products_and_its_caution(corpus):
    ciprofloxacin = corpus.get("drug:ciprofloxacin")
    assert ciprofloxacin is not None
    assert "Fluoroquinolones" in ciprofloxacin.body
    assert "500 mg tablet (oral)" in ciprofloxacin.body
    assert "tendon damage" in ciprofloxacin.body


def test_an_interaction_passage_says_what_the_clinic_does_about_it(corpus):
    interaction = corpus.get("interaction:pde5-nitrate")
    assert interaction is not None
    assert "contraindicated" in interaction.body
    assert "refused outright" in interaction.body


def test_a_class_passage_lists_its_members_and_its_cross_reactions(corpus):
    penicillin = corpus.get("drug_class:penicillin")
    assert penicillin is not None
    assert "Amoxicillin" in penicillin.body
    assert "Cephalosporins" in penicillin.body


def test_a_lab_passage_carries_the_ranges_results_are_flagged_against(corpus):
    fbc = corpus.get("lab_panel:fbc")
    assert fbc is not None
    assert "Haemoglobin" in fbc.body and "130-170 (male)" in fbc.body
    assert "Critical below 70" in fbc.body


def test_the_news2_passage_matches_the_score_the_clinic_actually_calculates(corpus):
    from app.models.clinical import Consciousness, News2Risk
    from app.services.news2 import MINIMUM_AGE, News2Input, calculate

    news2 = corpus.get("scoring:news2")
    assert news2 is not None
    assert str(MINIMUM_AGE) in news2.body

    # The bands the passage states are the bands the implementation produces.
    high = calculate(
        News2Input(
            respiratory_rate=25,
            spo2=91,
            on_supplemental_oxygen=True,
            systolic_bp=100,
            heart_rate=115,
            consciousness=Consciousness.ALERT,
            temperature_c=38.5,
        ),
        age_years=40,
    )
    assert high.score is not None and high.score >= 7 and high.risk is News2Risk.HIGH
    assert "7 or more is high" in news2.body
    single_three = calculate(
        News2Input(
            respiratory_rate=16,
            spo2=91,
            on_supplemental_oxygen=False,
            systolic_bp=120,
            heart_rate=70,
            consciousness=Consciousness.ALERT,
            temperature_c=37.0,
        ),
        age_years=40,
    )
    assert single_three.risk is News2Risk.LOW_MEDIUM
    assert "single parameter scores 3" in news2.body


def test_an_urgency_passage_says_it_is_an_urgency_and_not_a_diagnosis(corpus):
    heart = corpus.get("urgency:heart-attack")
    assert heart is not None
    assert "emergency" in heart.body and "help is needed now" in heart.body
    assert "not a diagnosis" in heart.body


# --- The condition passages, and what they deliberately leave out ------------------------------


def test_a_condition_passage_keeps_the_description_and_the_precautions(corpus):
    heart = corpus.get("condition:heart-attack")
    assert heart is not None
    assert "blood flow to the heart" in heart.body
    assert "call ambulance" in heart.body


def test_no_condition_passage_names_a_medicine_from_the_misaligned_column(corpus):
    """The dataset files varicose-vein advice under Heart attack: see the audit below."""
    for passage in corpus.by_kind("condition"):
        assert "Medicines the catalogue" not in passage.body
    heart = corpus.get("condition:heart-attack")
    assert heart is not None
    for wrong in ("compression stockings", "sclerotherapy", "laser treatments"):
        assert wrong not in heart.body.lower()
    assert "medication column is misaligned" in heart.body


def test_every_condition_passage_says_what_it_is_not(corpus):
    for passage in corpus.by_kind("condition"):
        assert "not from clinical guidance" in passage.body, passage.reference
        assert passage.origin, passage.reference


def test_the_dataset_list_cells_are_read_as_data_not_executed():
    """The advice columns hold Python literals; a corpus build must never evaluate one as code."""
    from app.knowledge.corpus import _listed

    assert _listed("['Aspirin', 'Rest']") == ["Aspirin", "Rest"]
    assert _listed("__import__('os').system('true')") == ["__import__('os').system('true')"]
    assert _listed(None) == []


# --- Serialisation -----------------------------------------------------------------------------


def test_the_summary_reports_what_was_built(corpus):
    summary = corpus_summary(corpus)
    assert summary["passages"] == len(corpus.passages)
    assert summary["checksum"] == corpus.checksum
    assert sum(summary["by_kind"].values()) == len(corpus.passages)
    assert 0 < summary["with_named_source"] < summary["passages"]


def test_the_corpus_can_be_written_out_for_review(corpus):
    document = json.loads(as_json(corpus))
    assert document["version"] == corpus.version
    assert len(document["passages"]) == len(corpus.passages)
    assert all(entry["citation"] for entry in document["passages"])


# --- The dataset audit ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def data_dir():
    return get_settings().SYMPTOM_DATA_DIR


def test_the_audit_finds_the_medication_column_shifted_by_one_row(data_dir):
    """The finding that keeps `medications.csv` out of the corpus.

    If this ever fails because the dataset was corrected, that is good news: re-read the audit,
    and the corpus can then include the column.
    """
    audit = audit_medications(data_dir)
    assert not audit.aligned
    assert len(audit.misplaced) >= 6
    # Every misplacement is the same one-row shift, which is what makes it a shift and not noise.
    assert {finding.offset for finding in audit.misplaced} == {-1}
    assert len(audit.shifted_band) >= 10


def test_the_audit_names_the_dangerous_rows(data_dir):
    audit = audit_medications(data_dir)
    by_condition = {finding.belongs_to: finding for finding in audit.findings}
    # Thrombolytics are filed one row early, so Heart attack gets the varicose-vein row instead.
    assert by_condition["Heart attack"].filed_under == "Dimorphic hemmorhoids(piles)"
    assert by_condition["Varicose veins"].filed_under == "Heart attack"
    assert "Heart attack" in audit.shifted_band


def test_the_audit_clears_the_diet_column(data_dir):
    audit = audit_diets(data_dir)
    assert audit.aligned
    assert len(audit.decisive) >= 10


def test_a_marker_in_two_rows_is_reported_as_ambiguous_rather_than_counted(data_dir):
    """ "Heart-Healthy Diet" appears twice, so it cannot settle where either row belongs."""
    audit = audit_diets(data_dir)
    ambiguous = [finding for finding in audit.findings if finding.verdict == "ambiguous"]
    assert ambiguous, "the audit must distinguish an ambiguous marker from a misplaced one"
    assert all(finding.offset is None for finding in ambiguous)


def test_an_audit_that_checks_nothing_does_not_report_success(tmp_path):
    (tmp_path / "medications.csv").write_text("Disease,Medication\nMade up condition,\"['Nothing']\"\n")
    audit = audit_medications(tmp_path)
    assert audit.decisive == () and audit.aligned is False


def test_the_audit_reads_the_shipped_files_in_file_order(data_dir):
    """The shift is a statement about row order, so the audit must not sort the rows away."""
    with (data_dir / "medications.csv").open(newline="", encoding="utf-8") as handle:
        first = next(csv.DictReader(handle))["Disease"]
    audit = audit_medications(data_dir)
    assert min(finding.expected_row for finding in audit.findings) >= 0
    assert first == "Fungal infection"


def test_no_passage_shows_an_internal_code_where_a_name_belongs(corpus):
    """A citation naming `drug:simvastatin` to a clinician is a defect, not a detail.

    Interaction sides are written `drug:<code>` or `class:<code>`. Looking a drug up by the whole
    string found nothing and printed it instead, so 22 of the 33 interaction passages were titled
    "Interaction: drug:simvastatin with drug:clarithromycin" — in the part of a passage retrieval
    weights most heavily and a clinician reads first.
    """
    showing = [
        (passage.reference, match.group(0))
        for passage in corpus.passages
        if (match := re.search(r"\b(?:drug|class):[a-z0-9-]+", passage.text))
    ]

    assert showing == []


def test_an_interaction_names_both_medicines_it_is_between(corpus):
    passage = corpus.get("interaction:simvastatin-clarithromycin")

    assert passage is not None
    assert passage.title == "Interaction: Simvastatin with Clarithromycin"


def test_a_class_level_interaction_lists_the_medicines_it_covers(corpus):
    """The rule is written between classes; a clinician asks by name, and has to find it by name."""
    passage = corpus.get("interaction:anticoagulant-nsaid")

    assert passage is not None
    assert "Applies to any of:" in passage.body
    for name in ("Warfarin", "Ibuprofen"):
        assert name in passage.body


def test_a_mixed_interaction_lists_the_named_drug_and_the_class_members(corpus):
    """One side a drug, the other a class — the case that silently produced no list at all."""
    passage = corpus.get("interaction:lithium-nsaid")

    assert passage is not None
    assert "Applies to any of: Lithium carbonate" in passage.body
    assert "Ibuprofen" in passage.body

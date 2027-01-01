"""Tests for the E6 evaluation harness.

The harness is the thing that decides whether a threshold is right, so a mistake in it would be
invisible and authoritative at the same time. These tests check its arithmetic on counts it can be
read off by hand, not on the real split.
"""

import csv
from pathlib import Path

import pytest

from app.ml.condition_kb import DEFAULT_TUNING, Tuning, get_knowledge_base
from app.services.condition_eval import (
    WRONG_ANSWER_COST,
    Outcome,
    Patient,
    Report,
    SweepResult,
    condition_index,
    coverage,
    default_grid,
    divergence_grid,
    evaluate,
    how_many_findings_it_takes,
    read_patients,
    sweep,
    wilson,
)


@pytest.fixture(scope="module")
def base():
    return get_knowledge_base()


#: The DDXPlus release is a 670 MB download fetched by `scripts/fetch_conditions.py`, so it is not
#: in the repository and is not on a CI runner. The two tests that need real patients skip without
#: it — checking for the file rather than for an empty result, because reading a missing path
#: raises before it can return nothing.
DDXPLUS = Path(__file__).resolve().parents[3] / ".data" / "conditions-raw" / "ddxplus"


@pytest.fixture(scope="module")
def real_patients():
    path = DDXPLUS / "release_validate_patients"
    if not path.exists():
        pytest.skip(f"{path} is absent — run `python -m scripts.fetch_conditions` for these two")
    return list(read_patients(path, limit=200))


def write_patients(directory: Path, rows: list[dict[str, str]]) -> Path:
    path = directory / "release_validate_patients"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["AGE", "DIFFERENTIAL_DIAGNOSIS", "SEX", "PATHOLOGY", "EVIDENCES", "INITIAL_EVIDENCE"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def test_reading_a_split_parses_the_quoted_evidence_list(tmp_path):
    path = write_patients(
        tmp_path,
        [
            {
                "AGE": "49",
                "DIFFERENTIAL_DIAGNOSIS": "[['GERD', 0.2]]",
                "SEX": "F",
                "PATHOLOGY": "GERD",
                "EVIDENCES": "['E_53', 'E_54_@_V_112']",
                "INITIAL_EVIDENCE": "E_53",
            }
        ],
    )
    patients = list(read_patients(path))
    assert len(patients) == 1
    assert patients[0].pathology == "GERD"
    # A categorical answer keeps its value: "burning pain" and "a cramp" are different evidence.
    assert patients[0].evidence == ("E_53", "E_54_@_V_112")
    assert patients[0].age == 49
    assert patients[0].sex == "F"


def test_a_row_with_unreadable_evidence_is_skipped_not_guessed(tmp_path):
    path = write_patients(
        tmp_path,
        [
            {
                "AGE": "3",
                "DIFFERENTIAL_DIAGNOSIS": "[]",
                "SEX": "M",
                "PATHOLOGY": "GERD",
                "EVIDENCES": "not a list at all",
                "INITIAL_EVIDENCE": "",
            },
            {
                "AGE": "x",
                "DIFFERENTIAL_DIAGNOSIS": "[]",
                "SEX": "M",
                "PATHOLOGY": "GERD",
                "EVIDENCES": "['E_53']",
                "INITIAL_EVIDENCE": "E_53",
            },
        ],
    )
    patients = list(read_patients(path))
    assert len(patients) == 1
    # An unparseable age is missing, not zero — a zero would be a two-month-old.
    assert patients[0].age is None


def test_limit_stops_reading_rather_than_filtering_afterwards(tmp_path):
    rows = [
        {
            "AGE": "20",
            "DIFFERENTIAL_DIAGNOSIS": "[]",
            "SEX": "F",
            "PATHOLOGY": "GERD",
            "EVIDENCES": "['E_53']",
            "INITIAL_EVIDENCE": "E_53",
        }
    ] * 10
    path = write_patients(tmp_path, rows)
    assert len(list(read_patients(path, limit=4))) == 4


def test_a_pathology_the_knowledge_base_does_not_hold_is_counted_and_not_scored(base):
    patients = [Patient(pathology="Something Invented", evidence=("E_53",), age=30, sex="F")]
    report = evaluate(patients, knowledge_base=base)
    assert report.patients == 1
    assert report.evaluable == 0
    assert report.answered == 0
    assert report.unknown_pathologies == {"Something Invented": 1}
    # It must not be silently counted as a miss, which would make coverage look worse than it is.
    assert report.missed == 0


def test_every_rate_names_the_denominator_it_was_computed_over(base):
    report = Report(tuning=DEFAULT_TUNING)
    # Three answered: two right at rank 1, one with truth at rank 4. One abstention.
    report.record(Outcome(True, 3, False, 1, 0.5), "a")
    report.record(Outcome(True, 3, False, 1, 0.5), "a")
    report.record(Outcome(True, 3, False, 4, 0.5), "a")
    report.record(Outcome(True, 1, True, None, 0.1), "a")
    data = report.as_dict()
    assert data["counts"]["answered"] == 3
    assert data["counts"]["abstained"] == 1
    assert data["of_patients_the_ranking_answered"]["top_1"] == pytest.approx(2 / 3, abs=1e-4)
    assert data["of_patients_the_ranking_answered"]["top_5"] == pytest.approx(1.0)
    # Over every evaluable patient the abstention counts against it, and the two figures differ.
    assert data["of_every_evaluable_patient"]["answered_and_top_1"] == pytest.approx(0.5)
    assert data["of_every_evaluable_patient"]["abstained"] == pytest.approx(0.25)


def test_an_answered_patient_whose_truth_is_nowhere_is_recorded_as_missed(base):
    report = Report(tuning=DEFAULT_TUNING)
    report.record(Outcome(True, 5, False, None, 0.6), "a")
    assert report.missed == 1
    assert report.top5 == 0
    assert report.as_dict()["counts"]["answered_but_truth_not_in_five"] == 1


def test_truncating_the_interview_changes_the_answer(base, real_patients):
    """The whole point of the curve: a patient who has said two things is a different case."""
    patients = real_patients
    few = evaluate(patients, knowledge_base=base, findings_limit=2)
    many = evaluate(patients, knowledge_base=base, findings_limit=12)
    assert few.evaluable == many.evaluable
    assert few.top1 < many.top1, "more findings should not make it worse"


def test_one_finding_is_refused_across_the_whole_split(base, real_patients):
    report = evaluate(real_patients, knowledge_base=base, findings_limit=1)
    assert report.answered == 0
    assert report.abstained == report.evaluable


def test_the_curve_reports_one_row_per_limit(base):
    patients = [
        Patient(pathology=base.conditions[0].name, evidence=tuple(base.conditions[0].likelihoods)[:6], age=30, sex="F")
    ]
    rows = how_many_findings_it_takes(patients, knowledge_base=base, limits=(1, 2, 3))
    assert [row["findings_given"] for row in rows] == [1, 2, 3]
    assert all("top_1_interval_when_answered" in row for row in rows)


def test_a_wrong_answer_costs_more_than_an_abstention(base):
    """The value judgement the selection score rests on, asserted rather than left implicit."""
    abstaining = Report(tuning=DEFAULT_TUNING)
    for _ in range(4):
        abstaining.record(Outcome(True, 1, True, None, 0.1), "a")

    confident = Report(tuning=DEFAULT_TUNING)
    for _ in range(4):
        confident.record(Outcome(True, 3, False, 7, 0.9), "a")

    assert SweepResult(DEFAULT_TUNING, abstaining).selection_score == 0.0
    assert SweepResult(DEFAULT_TUNING, confident).selection_score == pytest.approx(-WRONG_ANSWER_COST)
    assert (
        SweepResult(DEFAULT_TUNING, abstaining).selection_score > SweepResult(DEFAULT_TUNING, confident).selection_score
    )


def test_risk_and_coverage_are_reported_separately_from_the_score(base):
    report = Report(tuning=DEFAULT_TUNING)
    report.record(Outcome(True, 3, False, 1, 0.5), "a")
    report.record(Outcome(True, 3, False, 9, 0.5), "a")
    report.record(Outcome(True, 1, True, None, 0.1), "a")
    numbers = SweepResult(DEFAULT_TUNING, report).risk_coverage()
    assert numbers["coverage"] == pytest.approx(2 / 3, abs=1e-4)
    assert numbers["risk_top_1"] == pytest.approx(0.5)


def test_the_grids_vary_what_they_claim_to_vary():
    likelihoods = default_grid()
    assert len(likelihoods) == 27
    assert len({(t.unlisted_estimated, t.unlisted_profiles, t.shrinkage) for t in likelihoods}) == 27
    # The likelihood grid must not move the abstention thresholds, or the two sweeps confound.
    assert {t.minimum_divergence for t in likelihoods} == {DEFAULT_TUNING.minimum_divergence}
    assert {t.minimum_findings for t in likelihoods} == {DEFAULT_TUNING.minimum_findings}

    thresholds = divergence_grid(Tuning(unlisted_estimated=0.02))
    assert len(thresholds) == 15
    # And the threshold grid must hold the likelihood setting it was given.
    assert {t.unlisted_estimated for t in thresholds} == {0.02}


def test_a_sweep_orders_by_the_selection_score(base):
    patients = [
        Patient(pathology=base.conditions[0].name, evidence=tuple(base.conditions[0].likelihoods)[:5], age=30, sex="F")
    ]
    results = sweep(patients, knowledge_base=base, grid=default_grid()[:4], findings_limit=3)
    scores = [result.selection_score for result in results]
    assert scores == sorted(scores, reverse=True)


def test_coverage_counts_what_could_be_read_at_all(base):
    patients = [Patient(pathology="x", evidence=("E_53", "not-an-evidence-key"), age=1, sex="M")]
    numbers = coverage(patients, knowledge_base=base)
    assert numbers["evidence_items_offered"] == 2
    assert numbers["evidence_items_recognised"] == 1
    assert numbers["share_recognised"] == pytest.approx(0.5)


def test_the_condition_index_matches_a_pathology_by_name(base):
    index = condition_index(base)
    name = base.conditions[0].name
    assert index[name.lower()] == base.conditions[0].id


def test_wilson_stays_inside_zero_and_one_at_the_extremes():
    low, high = wilson(0, 50)
    assert low == 0.0 and high < 1.0
    low, high = wilson(50, 50)
    assert high == 1.0 and low > 0.0
    # And it is wider on fewer observations.
    narrow = wilson(90, 100)
    wide = wilson(9, 10)
    assert (wide[1] - wide[0]) > (narrow[1] - narrow[0])


def test_wilson_on_nothing_is_not_a_crash():
    assert wilson(0, 0) == (0.0, 0.0)

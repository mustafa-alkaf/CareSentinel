"""E5 scoring: the SUS, the intervals, and the refusals.

Every number this produces goes into a write-up, so the tests check the ones that are easy to get
wrong and stay plausible: a reversed SUS item, a normal interval where a t-interval belongs, and a
completion rate of 100% with no uncertainty.
"""

import json
from pathlib import Path

import pytest

from app.services.usability import (
    SUS_PUBLISHED_MEAN,
    InvalidResponse,
    mean_interval,
    proportion_interval,
    read_participant,
    score_study,
    score_task,
    sus_grade,
    sus_score,
)

#: The repository root, which is where the task scenarios and the responses live.
REPO = Path(__file__).resolve().parents[3]

BEST = [5, 1, 5, 1, 5, 1, 5, 1, 5, 1]
WORST = [1, 5, 1, 5, 1, 5, 1, 5, 1, 5]
MIDDLE = [3] * 10


def _response(identifier="P1", role="doctor", sus=None, tasks=None):
    return {
        "participant": identifier,
        "role": role,
        "sus": sus,
        "tasks": tasks or [{"id": "D1", "outcome": "success", "seconds": 100, "ease": 6}],
    }


# --- The System Usability Scale ------------------------------------------------------------


def test_the_best_possible_answers_score_100_and_the_worst_score_0():
    assert sus_score(BEST) == 100.0
    assert sus_score(WORST) == 0.0


def test_answering_neither_agree_nor_disagree_throughout_scores_50():
    assert sus_score(MIDDLE) == 50.0


def test_the_negatively_worded_items_are_reversed():
    """Agreeing with every item is not praise: half of them say the system is bad.

    Scoring all fives as enthusiasm is the classic SUS error, and it produces a flattering number
    from a questionnaire that was answered carelessly.
    """
    assert sus_score([5] * 10) == 50.0
    assert sus_score([1] * 10) == 50.0


def test_a_single_item_changes_the_score_by_two_and_a_half_points():
    better = MIDDLE.copy()
    better[0] = 4  # "I would like to use this frequently" — positively worded.
    assert sus_score(better) == 52.5
    worse = MIDDLE.copy()
    worse[1] = 4  # "unnecessarily complex" — negatively worded, so agreement costs.
    assert sus_score(worse) == 47.5


def test_a_questionnaire_that_is_not_the_questionnaire_is_refused():
    with pytest.raises(InvalidResponse, match="10 items"):
        sus_score([4] * 9)
    with pytest.raises(InvalidResponse, match="integer 1–5"):
        sus_score([4, 2, 4, 2, 4, 2, 4, 2, 4, 6])
    with pytest.raises(InvalidResponse, match="integer 1–5"):
        sus_score([4, 2, 4, 2, 4, 2, 4, 2, 4, 0])


def test_the_published_mean_grades_no_better_than_a_d():
    """68 is average, and average is not good. A curve that called it a B would be flattery."""
    assert sus_grade(SUS_PUBLISHED_MEAN) == "D"
    assert sus_grade(85.0) == "A"
    assert sus_grade(72.8) == "C"
    assert sus_grade(40.0) == "F"


# --- Intervals -------------------------------------------------------------------------------


def test_a_small_sample_gets_a_t_interval_and_not_a_normal_one():
    """Five observations need a multiplier of 2.78, not 1.96; 1.96 would understate this by 40%."""
    interval = mean_interval([70.0, 80.0, 60.0, 90.0, 75.0])
    assert interval.estimate == 75.0
    half_width = interval.high - interval.estimate
    assert 13.0 < half_width < 14.5  # 2.776 * 11.18 / sqrt(5) ≈ 13.9
    assert half_width > 1.96 * 11.18 / 5**0.5  # strictly wider than the normal interval


def test_one_observation_has_a_mean_and_admits_to_having_no_interval():
    interval = mean_interval([72.5])
    assert interval.estimate == 72.5
    assert interval.low != interval.low  # nan rather than zero width


def test_nothing_at_all_is_refused_rather_than_averaged():
    with pytest.raises(InvalidResponse, match="No values"):
        mean_interval([])


def test_four_successes_out_of_four_is_not_certainty():
    """The textbook interval says 100% ± 0% here, which claims certainty from four observations."""
    interval = proportion_interval(4, 4)
    assert interval.estimate == 100.0
    assert interval.high == 100.0
    assert interval.low < 60.0


def test_no_successes_out_of_four_is_not_certainty_either():
    interval = proportion_interval(0, 4)
    assert interval.estimate == 0.0
    assert interval.low == 0.0
    assert interval.high > 40.0


def test_the_interval_narrows_as_participants_are_added():
    few = proportion_interval(4, 5)
    many = proportion_interval(40, 50)
    assert few.estimate == many.estimate == 80.0
    assert (few.high - few.low) > (many.high - many.low) * 2


def test_an_impossible_proportion_is_refused():
    with pytest.raises(InvalidResponse, match="not possible"):
        proportion_interval(5, 4)
    with pytest.raises(InvalidResponse, match="not a number"):
        proportion_interval(0, 0)


# --- Reading a response file -----------------------------------------------------------------


def test_a_response_missing_what_it_needs_is_refused_with_the_field_named():
    with pytest.raises(InvalidResponse, match="'role'"):
        read_participant({"participant": "P1", "tasks": [{"id": "D1", "outcome": "success"}]})
    with pytest.raises(InvalidResponse, match="at least one task"):
        read_participant({"participant": "P1", "role": "doctor", "tasks": []})


def test_an_outcome_that_is_not_one_of_the_three_is_refused():
    with pytest.raises(InvalidResponse, match="Outcome must be"):
        read_participant(_response(tasks=[{"id": "D1", "outcome": "partial"}]))


def test_an_ease_answer_off_the_scale_is_refused():
    with pytest.raises(InvalidResponse, match="1–7"):
        read_participant(_response(tasks=[{"id": "D1", "outcome": "success", "ease": 8}]))


def test_time_cannot_run_backwards():
    with pytest.raises(InvalidResponse, match="negative time"):
        read_participant(_response(tasks=[{"id": "D1", "outcome": "success", "seconds": -1}]))


def test_a_bad_questionnaire_fails_when_the_file_is_read_not_when_it_is_scored():
    with pytest.raises(InvalidResponse, match="10 items"):
        read_participant(_response(sus=[4, 4, 4]))


def test_a_participant_who_skipped_the_questionnaire_still_counts_for_their_tasks():
    person = read_participant(_response(sus=None))
    assert person.sus_score is None
    assert len(person.tasks) == 1


# --- A whole study ------------------------------------------------------------------------------


def test_an_assisted_task_is_neither_a_success_nor_a_failure():
    """A participant who got there after a hint did not fail, and counting it as success hides the hint."""
    result = score_task(
        "D2",
        [
            {"id": "D2", "outcome": "success"},
            {"id": "D2", "outcome": "assisted"},
            {"id": "D2", "outcome": "failure"},
        ],
    )
    assert (result.successes, result.assisted, result.failures) == (1, 1, 1)
    assert result.completion.estimate == pytest.approx(33.33, abs=0.01)


def test_a_task_nobody_was_timed_on_reports_no_time_rather_than_zero():
    result = score_task("D2", [{"id": "D2", "outcome": "success"}])
    assert result.seconds is None
    assert result.ease is None
    assert result.as_report()["seconds"] is None


def test_a_study_is_scored_per_task_and_overall():
    people = [
        read_participant(
            _response(
                identifier="P1",
                sus=[4, 2, 4, 2, 4, 2, 4, 2, 4, 2],
                tasks=[
                    {"id": "A1", "outcome": "success", "seconds": 120, "ease": 6},
                    {"id": "A2", "outcome": "failure", "seconds": 200, "ease": 2},
                ],
            )
        ),
        read_participant(
            _response(
                identifier="P2",
                sus=[5, 1, 5, 1, 4, 2, 4, 2, 5, 1],
                tasks=[
                    {"id": "A1", "outcome": "success", "seconds": 90, "ease": 7},
                    {"id": "A2", "outcome": "assisted", "seconds": 240, "ease": 3},
                ],
            )
        ),
    ]
    report = score_study(people)

    assert report["participants"] == 2
    assert report["task_attempts"] == 4
    assert report["completion_percent"]["estimate"] == 50.0
    assert [task["task"] for task in report["tasks"]] == ["A1", "A2"]
    assert report["tasks"][0]["completion_percent"]["estimate"] == 100.0
    assert report["tasks"][1]["success"] == 0
    assert report["sus"]["responses"] == 2
    assert report["sus"]["published_mean"] == SUS_PUBLISHED_MEAN
    assert "not a percentage" in report["sus"]["reading"]


def test_a_study_with_nobody_in_it_is_refused():
    with pytest.raises(InvalidResponse, match="No participants"):
        score_study([])


def test_the_sus_section_is_absent_rather_than_zero_when_nobody_answered_it():
    report = score_study([read_participant(_response(sus=None))])
    assert report["sus"] is None
    assert report["task_attempts"] == 1


# --- The task scenarios that ship with the repository --------------------------------------------


def test_the_shipped_task_scenarios_are_readable_and_complete():
    tasks = json.loads((REPO / "data" / "usability" / "tasks.json").read_text())
    assert tasks["version"]
    assert len(tasks["sus"]["items"]) == 10
    assert len(tasks["sus"]["scale"]) == 5
    for task in tasks["tasks"]:
        assert set(task) >= {"id", "role", "goal", "succeeds_when", "screens", "minutes"}
        # A task written as a click path measures whether somebody can follow instructions.
        assert "click" not in task["goal"].lower()
        assert task["minutes"] > 0


def test_every_shipped_scenario_names_a_role_the_system_has():
    from app.core.security import KNOWN_ROLES

    tasks = json.loads((REPO / "data" / "usability" / "tasks.json").read_text())
    assert {task["role"] for task in tasks["tasks"]} <= set(KNOWN_ROLES)


def test_the_example_response_is_marked_as_one():
    """Otherwise invented answers would be scored into a reported result."""
    responses = REPO / "data" / "usability" / "responses"
    for path in responses.glob("*.json"):
        document = json.loads(path.read_text())
        if document.get("example"):
            read_participant(document)  # it must still be a valid response
        else:
            assert "name" not in document, f"{path.name} must identify a participant by code only"


# --- The command ---------------------------------------------------------------------------


def test_the_scoring_command_refuses_to_report_a_study_with_no_participants(tmp_path, capsys):
    """An E5 section with no participants is an honest gap. One with invented participants is not."""
    from scripts.score_usability import main

    assert main(["--responses", str(tmp_path)]) == 1
    assert "needs real participants" in capsys.readouterr().err


def test_the_scoring_command_refuses_a_directory_that_is_not_there(tmp_path, capsys):
    from scripts.score_usability import main

    assert main(["--responses", str(tmp_path / "nowhere")]) == 1
    assert "docs/e5-usability.md" in capsys.readouterr().err


def test_the_scoring_command_leaves_example_files_out_unless_asked(capsys):
    from scripts.score_usability import main

    responses = str(REPO / "data" / "usability" / "responses")
    assert main(["--responses", responses]) == 1
    assert "example file(s) ignored" in capsys.readouterr().err
    assert main(["--responses", responses, "--include-examples"]) == 0
    assert "participant" in capsys.readouterr().out


def test_the_scoring_command_names_the_file_that_cannot_be_scored(tmp_path, capsys):
    (tmp_path / "P9.json").write_text(json.dumps({"participant": "P9", "role": "doctor", "tasks": []}))
    from scripts.score_usability import main

    assert main(["--responses", str(tmp_path)]) == 1
    assert "P9.json" in capsys.readouterr().err


def test_the_scoring_command_writes_a_report_that_records_the_task_version(tmp_path):
    from scripts.score_usability import main

    report = tmp_path / "e5.json"
    assert (
        main(
            [
                "--responses",
                str(REPO / "data" / "usability" / "responses"),
                "--include-examples",
                "--report",
                str(report),
            ]
        )
        == 0
    )
    written = json.loads(report.read_text())
    assert written["tasks_version"] == json.loads((REPO / "data" / "usability" / "tasks.json").read_text())["version"]
    assert written["participants"] == 1

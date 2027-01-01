"""The outbreak simulator, and the experiment built on it."""

from datetime import date, timedelta

import pytest

from app.services import e3
from app.services.detection import Detector, run_all
from app.services.simulation import (
    CLINIC_WEEK,
    FLAT_WEEK,
    Baseline,
    Outbreak,
    Shape,
    published_counts,
    series_of,
    simulate,
)

FLAT = Baseline(daily_mean=10.0, weekday=FLAT_WEEK)


# --- The simulator ------------------------------------------------------------------


def test_the_same_seed_gives_the_same_series():
    """Every number in the write-up has to be reproducible from the command that made it."""
    first = simulate(days=60, baseline=FLAT, seed=7)
    again = simulate(days=60, baseline=FLAT, seed=7)
    other = simulate(days=60, baseline=FLAT, seed=8)

    assert first.counts == again.counts
    assert first.counts != other.counts


def test_a_series_with_no_outbreak_has_no_outbreak_days():
    simulated = simulate(days=60, baseline=FLAT, seed=1)

    assert simulated.outbreak_days == frozenset()
    assert not simulated.is_outbreak(30)


def test_the_answer_key_names_exactly_the_outbreak_days():
    simulated = simulate(
        days=60,
        baseline=FLAT,
        outbreak=Outbreak(starting_day=40, days=5, shape=Shape.STEP, magnitude=1.0),
        seed=1,
    )

    assert sorted(simulated.outbreak_days) == [40, 41, 42, 43, 44]
    assert simulated.is_outbreak(44) and not simulated.is_outbreak(45)


def test_a_step_is_level_and_a_ramp_builds_to_its_last_day():
    outbreak = Outbreak(starting_day=0, days=10, shape=Shape.STEP, magnitude=1.0)
    ramp = Outbreak(starting_day=0, days=10, shape=Shape.RAMP, magnitude=1.0)

    assert [outbreak.extra(day, 10.0) for day in range(10)] == [10.0] * 10
    rising = [ramp.extra(day, 10.0) for day in range(10)]
    assert rising[0] == 0.0
    assert rising == sorted(rising)
    assert rising[-1] == pytest.approx(10.0)


def test_an_epidemic_curve_peaks_early_and_trails_off():
    outbreak = Outbreak(starting_day=0, days=21, shape=Shape.EPIDEMIC, magnitude=1.0)

    curve = [outbreak.extra(day, 10.0) for day in range(21)]

    assert curve.index(max(curve)) < 21 // 2, "a point-source outbreak peaks in its first half"
    assert curve[-1] < max(curve)
    assert max(curve) == pytest.approx(10.0)


def test_nothing_is_added_outside_the_outbreak():
    outbreak = Outbreak(starting_day=10, days=5, shape=Shape.STEP, magnitude=2.0)

    assert outbreak.extra(9, 10.0) == 0.0
    assert outbreak.extra(15, 10.0) == 0.0
    assert outbreak.extra(10, 10.0) > 0.0


def test_the_clinic_week_is_busy_on_monday_and_quiet_at_the_weekend():
    baseline = Baseline(daily_mean=10.0, weekday=CLINIC_WEEK)

    monday = baseline.expected(0, 0)
    sunday = baseline.expected(6, 6)

    assert monday > 10.0 > sunday


def test_a_trend_moves_the_baseline_and_is_a_baseline_problem_not_an_outbreak():
    growing = Baseline(daily_mean=10.0, weekday=FLAT_WEEK, trend_per_day=0.01)

    assert growing.expected(0, 0) == pytest.approx(10.0)
    assert growing.expected(100, 0) == pytest.approx(20.0)


@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        ({"days": 0}, "at least one day"),
        ({"days": 10, "outbreak": Outbreak(starting_day=10)}, "outside the series"),
        ({"days": 10, "outbreak": Outbreak(starting_day=-1)}, "outside the series"),
    ],
)
def test_a_series_that_cannot_be_generated_is_an_error(arguments, says):
    with pytest.raises(ValueError, match=says):
        simulate(**arguments)


def test_suppression_reads_back_as_a_zero_which_is_the_loss_being_measured():
    assert published_counts((0, 1, 4, 5, 20), minimum_count=5) == (0, 0, 0, 5, 20)


# --- The property the whole experiment rests on ------------------------------------------------


def test_a_detector_run_over_a_whole_series_says_what_it_would_have_said_each_day():
    """Causality. E3 runs each detector once over a finished series, which is only the same thing
    as running it afresh every morning if no day's score can see the days after it."""
    simulated = simulate(
        days=80,
        baseline=Baseline(daily_mean=8.0),
        outbreak=Outbreak(starting_day=60, days=8, shape=Shape.RAMP, magnitude=2.0),
        seed=3,
    )
    whole = series_of(simulated, starting=date(2027, 1, 4))
    over_all = run_all(whole)

    for day in range(40, 80, 7):
        so_far = run_all(whole[: day + 1])
        for detector in Detector:
            today = so_far[detector][-1]
            same = over_all[detector][day]
            assert today.alarm == same.alarm, detector
            assert today.statistic == same.statistic, detector
            assert today.expected == same.expected, detector


def test_the_series_handed_to_a_detector_is_dense_and_in_order():
    simulated = simulate(days=30, baseline=FLAT, seed=2)

    observations = series_of(simulated, starting=date(2027, 3, 1))

    assert [item.on for item in observations] == [date(2027, 3, 1) + timedelta(days=day) for day in range(30)]
    assert [item.count for item in observations] == list(simulated.counts)


# --- The experiment ------------------------------------------------------------------


@pytest.fixture(scope="module")
def small() -> e3.Report:
    """A short run of the two scenarios the suppression question is actually asked in."""
    chosen = [scenario for scenario in e3.scenarios() if scenario.name.startswith("rare syndrome")]
    return e3.run(runs=30, minimum_count=5, chosen=chosen)


def test_a_scenario_with_nothing_to_find_has_no_detection_rate(small):
    """Zero per cent detected would be a category error, not a result."""
    control = small.of("rare syndrome, control", e3.TRUE_COUNTS)

    for measured in control.measured:
        assert measured.detection_rate is None
        assert measured.false_alarms_per_month is not None


def test_a_sustained_rise_in_a_rare_syndrome_is_found_by_most_methods(small):
    step = small.of("rare syndrome, step", e3.TRUE_COUNTS)

    found = {measured.detector: measured.detection_rate for measured in step.measured}
    assert found[Detector.C3] is not None and found[Detector.C3] > 0.8
    assert found[Detector.DAY_OF_WEEK] is not None and found[Detector.DAY_OF_WEEK] > 0.8
    assert all(rate is not None and rate > 0.4 for rate in found.values())


def test_suppression_is_paid_for_in_false_alarms_and_not_in_missed_outbreaks(small):
    """The finding E3 exists to produce, and not the one the design expected. Zeroing the quiet
    days flattens the baseline, so an ordinary busy day starts to look aberrant; what is lost is
    specificity, while detection is very nearly unchanged."""
    for scenario in ("rare syndrome, control", "rare syndrome, step"):
        true = small.of(scenario, e3.TRUE_COUNTS)
        shown = small.of(scenario, e3.PUBLISHED_COUNTS)
        for detector in (Detector.C1, Detector.C2, Detector.C3):
            before = true.of(detector).false_alarms_per_month
            after = shown.of(detector).false_alarms_per_month
            assert before is not None and after is not None
            assert after > before, f"{scenario}/{detector}"

    step_true = small.of("rare syndrome, step", e3.TRUE_COUNTS).of(Detector.C2).detection_rate
    step_shown = small.of("rare syndrome, step", e3.PUBLISHED_COUNTS).of(Detector.C2).detection_rate
    assert step_true is not None and step_shown is not None
    assert abs(step_true - step_shown) < 0.2


def test_the_same_run_gives_the_same_report():
    chosen = [scenario for scenario in e3.scenarios() if scenario.name == "rare syndrome, step"]

    first = e3.run(runs=10, chosen=chosen)
    again = e3.run(runs=10, chosen=chosen)

    assert first.as_dict() == again.as_dict()


def test_the_report_says_what_it_cannot_support(small):
    body = small.as_dict()

    assert "over-dispersed" in body["notice"], "the Poisson assumption is stated, not hidden"
    assert body["arms"] == [e3.TRUE_COUNTS, e3.PUBLISHED_COUNTS]
    assert body["minimum_count"] == 5
    assert small.table()

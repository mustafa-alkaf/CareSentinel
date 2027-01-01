"""The detectors: what each one notices, what it misses, and what it refuses to say."""

from datetime import date, timedelta

import pytest

from app.services.detection import (
    C3_LIMIT,
    SIGMA_FLOOR,
    Cusum,
    DayOfWeek,
    Detector,
    Ears,
    Observation,
    cusum,
    day_of_week,
    ears,
    run_all,
)

START = date(2027, 1, 4)  # a Monday, so the weekday tests read the way they look


def make(counts, start: date = START) -> list[Observation]:
    return [Observation(on=start + timedelta(days=offset), count=count) for offset, count in enumerate(counts)]


def alarms(scores) -> list[date]:
    return [score.on for score in scores if score.alarm]


def day(offset: int) -> date:
    return START + timedelta(days=offset)


# --- What a detector will not say ------------------------------------------------------------


def test_a_day_with_too_little_history_gets_no_score_rather_than_a_guess():
    scores = ears(make([4] * 12), detector=Detector.C1)

    assert [score.scored for score in scores[:7]] == [False] * 7
    assert all(score.alarm is False for score in scores[:7])
    assert all(score.statistic is None and score.expected is None for score in scores[:7])
    assert scores[7].scored
    assert scores[0].basis == 0 and scores[3].basis == 3  # how much history there was


def test_c2_needs_two_more_days_than_c1_because_it_skips_two():
    series = make([4] * 14)

    assert next(index for index, score in enumerate(ears(series, detector=Detector.C1)) if score.scored) == 7
    assert next(index for index, score in enumerate(ears(series, detector=Detector.C2)) if score.scored) == 9


def test_every_day_is_scored_not_only_the_alarms():
    """A detector that reported only its alarms could not be evaluated."""
    scores = ears(make([4] * 20), detector=Detector.C2)

    assert len(scores) == 20
    assert all(score.count == 4 for score in scores)
    assert alarms(scores) == []


def test_an_unknown_detector_is_not_silently_an_ears_one():
    with pytest.raises(ValueError):
        ears(make([1] * 20), detector=Detector.CUSUM)


# --- The arithmetic, where it can be checked by hand -------------------------------------------


def test_a_flat_baseline_is_given_the_sigma_floor_and_not_a_zero_divisor():
    """Seven days of nothing, then four cases: the statistic is the count, by construction."""
    scores = ears(make([0] * 7 + [4]), detector=Detector.C1)

    assert scores[7].expected == 0
    assert scores[7].statistic == pytest.approx(4 / SIGMA_FLOOR)
    assert scores[7].threshold == pytest.approx(3 * SIGMA_FLOOR)
    assert scores[7].alarm


def test_three_deviations_exactly_is_not_an_alarm():
    """The published rule is C1 *above* three, and a boundary that drifts is a boundary nobody
    can reproduce."""
    scores = ears(make([0] * 7 + [3]), detector=Detector.C1)

    assert scores[7].statistic == pytest.approx(3.0)
    assert not scores[7].alarm
    assert ears(make([0] * 7 + [4]), detector=Detector.C1)[7].alarm


def test_the_threshold_is_in_counts_so_it_can_be_drawn_on_the_series():
    scores = ears(make([4] * 14 + [30]), detector=Detector.C2)

    spike = scores[14]
    assert spike.expected == 4.0
    assert spike.threshold == 4.0 + 3 * SIGMA_FLOOR
    assert spike.count > spike.threshold and spike.alarm


def test_c2_leaves_a_gap_so_the_outbreak_is_not_part_of_its_own_baseline():
    """C1's baseline ends yesterday; C2's ends three days ago. On the second day of a rise that
    is the difference between a baseline of 4 and a baseline that has already moved."""
    series = make([4] * 12 + [20, 20])

    assert ears(series, detector=Detector.C1)[13].expected > 4.0
    assert ears(series, detector=Detector.C2)[13].expected == 4.0


# --- What each one finds ------------------------------------------------------------


def test_every_detector_finds_a_large_single_day_spike():
    series = make([4] * 28 + [40] + [4] * 3)  # four weeks first, so the weekday baseline exists too

    found = run_all(series)

    for detector in Detector:
        assert day(28) in alarms(found[detector]), detector


def test_c1_loses_a_slow_rise_to_its_own_baseline_and_c2_does_not():
    """The reason C2 exists. C1's baseline is yesterday, so a rise held for a week becomes normal;
    this is the failure a single-day test cannot fix by lowering its threshold."""
    series = make([5] * 14 + [8, 9, 10, 11, 12, 13])

    c1 = alarms(ears(series, detector=Detector.C1))
    c2 = alarms(ears(series, detector=Detector.C2))

    assert len(c1) < len(c2)
    assert c2[-1] > c1[-1]


def test_c3_accumulates_three_days_and_so_finds_what_no_single_day_crosses():
    """Three days each a little under two deviations: no C2 alarm, and a C3 one."""
    series = make([0] * 9 + [2, 2, 2])

    c2 = ears(series, detector=Detector.C2)
    c3 = ears(series, detector=Detector.C3)

    assert alarms(c2) == []
    assert c3[11].statistic == pytest.approx(3 * (2 - 1))
    assert c3[11].statistic > C3_LIMIT and c3[11].alarm


def test_cusum_holds_what_it_has_seen_and_resets_after_it_alarms():
    series = make([5] * 14 + [9] * 8)

    scores = cusum(series)
    raised = alarms(scores)

    assert raised, "a rise held for a week is what a CUSUM is for"
    alarming = next(score for score in scores if score.alarm)
    following = next(score for score in scores if score.on > alarming.on)
    assert alarming.statistic is not None and following.statistic is not None
    # The sum starts again from nothing, so the next alarm is the next rise and not this one.
    assert following.statistic < alarming.statistic


def test_a_quiet_series_raises_nothing_from_any_detector():
    series = make([4, 5, 4, 6, 5, 4, 5] * 6)

    for detector, scores in run_all(series).items():
        assert alarms(scores) == [], detector


# --- The weekday baseline ------------------------------------------------------------


def test_neither_baseline_alarms_on_the_shape_of_an_ordinary_week():
    """Worth knowing, and not what this project assumed: a seven-day baseline holds exactly one of
    each weekday, so a clinic that is always busy on Mondays does not alarm every Monday."""
    weeks = make([20, 6, 6, 6, 6, 2, 2] * 6)

    assert alarms(day_of_week(weeks)) == []
    assert alarms(ears(weeks, detector=Detector.C2)) == []


def test_the_weekday_baseline_expects_a_monday_and_a_weekly_one_expects_an_average():
    """What the weekday baseline buys is not the pattern, it is the width. Against five Mondays
    of 20 a Monday of 24 stands out; against a week averaging seven with a wide spread it does
    not, and the wide spread is the weekly pattern itself."""
    weeks = make([20, 6, 6, 6, 6, 2, 2] * 5 + [24, 6, 6, 6, 6, 2, 2])
    monday = day(35)

    weekday = next(score for score in day_of_week(weeks) if score.on == monday)
    weekly = next(score for score in ears(weeks, detector=Detector.C2) if score.on == monday)

    assert weekday.expected == 20.0
    assert weekly.expected == pytest.approx(48 / 7)
    assert weekday.alarm
    assert not weekly.alarm


def test_the_weekday_baseline_says_nothing_until_it_has_enough_weeks():
    scores = day_of_week(make([5] * 21), settings=DayOfWeek(weeks=5, least_weeks=3))

    assert [score.scored for score in scores[:21]] == [False] * 21
    assert scores[20].basis == 2  # two earlier Wednesdays, and three are needed


def test_the_weekday_baseline_finds_a_monday_that_is_wrong_for_a_monday():
    series = make([20, 6, 6, 6, 6, 2, 2] * 5 + [60, 6, 6, 6, 6, 2, 2])

    assert alarms(day_of_week(series)) == [day(35)]


# --- The parameters are visible and can be argued with -----------------------------------------


def test_the_tuning_is_a_parameter_and_not_a_constant():
    series = make([4] * 14 + [7])

    assert not ears(series, detector=Detector.C2)[14].alarm
    assert ears(series, detector=Detector.C2, settings=Ears(lag=2, deviations=2.0))[14].alarm


def test_a_tighter_cusum_limit_alarms_sooner():
    series = make([5] * 14 + [8] * 8)

    slow = alarms(cusum(series, settings=Cusum(limit=5.0)))
    quick = alarms(cusum(series, settings=Cusum(limit=2.0)))

    assert quick and (not slow or quick[0] < slow[0])


def test_each_detector_records_what_it_ran_with():
    from app.services.detection import describe

    for detector in Detector:
        assert describe(detector)
    assert "lag=0" in describe(Detector.C1)
    assert "lag=2" in describe(Detector.C2)
    assert "limit=" in describe(Detector.CUSUM)

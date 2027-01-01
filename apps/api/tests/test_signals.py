"""Running the detectors over stored counts, and what is kept when one of them alarms."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models.surveillance import ALL_PRESENTATIONS, ALL_SOURCES, EventSource, OutbreakSignal
from app.services import signals
from app.services.detection import Detector
from tests.clinic_support import API, bearer
from tests.test_counts import event, write

SPIKE_ON = date(2027, 2, 15)


def quiet_weeks(db, *, until: date, daily: int = 4, days: int = 42, **extra) -> None:
    """A settled clinic: the same few presentations a day, for long enough to be a baseline."""
    for offset in range(days, 0, -1):
        write(db, *[event(until - timedelta(days=offset), **extra) for _ in range(daily)])


@pytest.fixture
def analyst(make_token):
    return bearer(make_token(roles=["public_health_analyst"], subject="kc-analyst"))


# --- Running detection ------------------------------------------------------------------


def test_a_quiet_day_after_quiet_weeks_raises_nothing(db_session):
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(4)])

    run = signals.detect(db_session, on=SPIKE_ON)

    assert run.scored > 0, "the detectors had history and did look"
    assert run.alarms == 0
    assert run.written == 0
    assert db_session.scalars(select(OutbreakSignal)).all() == []


def test_a_spike_is_recorded_with_the_method_that_found_it(db_session):
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])

    run = signals.detect(db_session, on=SPIKE_ON)

    assert run.written == run.alarms > 0
    rows = db_session.scalars(select(OutbreakSignal)).all()
    found = {row.detector for row in rows}
    assert {Detector.C1.value, Detector.C2.value, Detector.C3.value} <= found
    row = next(row for row in rows if row.detector == Detector.C2.value)
    assert row.occurred_on == SPIKE_ON
    assert row.observed == 40
    assert row.expected == pytest.approx(4.0)
    assert row.threshold < row.observed
    assert row.statistic > 3
    assert "lag=2" in row.parameters  # reproducible years later
    assert row.definitions_version
    assert row.detected_at is not None


def test_a_syndrome_is_watched_on_all_three_streams(db_session):
    """The triage stream and the coded stream are the point of the pillar, so both are run, and so
    is the two of them together."""
    quiet_weeks(db_session, until=SPIKE_ON, source=EventSource.TRIAGE, district="unknown")
    write(db_session, *[event(SPIKE_ON, source=EventSource.TRIAGE, district="unknown") for _ in range(40)])

    signals.detect(db_session, on=SPIKE_ON)

    raised = {row.stream for row in db_session.scalars(select(OutbreakSignal)).all()}
    assert raised == {ALL_SOURCES, EventSource.TRIAGE.value}
    assert EventSource.ENCOUNTER.value not in raised  # nothing happened on that stream


def test_a_syndrome_rise_does_not_become_an_alarm_on_every_syndrome(db_session):
    quiet_weeks(db_session, until=SPIKE_ON, syndrome="gastrointestinal")
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON, syndrome="gastrointestinal") for _ in range(40)])
    write(db_session, *[event(SPIKE_ON) for _ in range(4)])

    signals.detect(db_session, on=SPIKE_ON)

    assert {row.syndrome for row in db_session.scalars(select(OutbreakSignal)).all()} == {"gastrointestinal"}


def test_running_the_same_day_again_records_nothing_and_changes_nothing(db_session):
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])

    first = signals.detect(db_session, on=SPIKE_ON)
    before = {row.id: row.detected_at for row in db_session.scalars(select(OutbreakSignal)).all()}
    again = signals.detect(db_session, on=SPIKE_ON)

    assert again.alarms == first.alarms
    assert again.written == 0
    assert again.already_known == again.alarms
    after = {row.id: row.detected_at for row in db_session.scalars(select(OutbreakSignal)).all()}
    assert after == before  # kept as first written, timestamps included


def test_a_day_with_no_history_behind_it_raises_nothing(db_session):
    """A clinic's first week cannot be compared with anything, and a guess would be worse."""
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])

    run = signals.detect(db_session, on=SPIKE_ON)

    assert run.scored == 0
    assert run.alarms == 0


def test_a_span_is_judged_one_day_at_a_time_and_only_what_accumulates_carries_over(db_session):
    """The day after a spike is back to normal, and the single-day tests say so. C3 and the CUSUM
    are still holding what they saw, which is what they are for and not a leak from one day into
    the next: each day is judged with what was known on that day."""
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])
    after = SPIKE_ON + timedelta(days=1)
    write(db_session, *[event(after) for _ in range(4)])

    runs = signals.detect_over(db_session, starting=SPIKE_ON, ending=after)

    assert [run.on for run in runs] == [SPIKE_ON, after]
    assert runs[1].alarms < runs[0].alarms
    carried = {row.detector for row in db_session.scalars(select(OutbreakSignal)).all() if row.occurred_on == after}
    assert carried <= {Detector.C3.value, Detector.CUSUM.value}
    assert Detector.C1.value not in carried and Detector.C2.value not in carried


def test_a_backwards_span_is_refused(db_session):
    with pytest.raises(ValueError):
        signals.detect_over(db_session, starting=SPIKE_ON, ending=SPIKE_ON - timedelta(days=1))


def test_an_unscored_day_cannot_be_written_as_an_alarm(db_session):
    """Defence against a detector that reports an alarm it has no statistic for."""
    from app.services.detection import Observation, Score

    unscored = Score(
        on=SPIKE_ON,
        count=40,
        detector=Detector.C2,
        alarm=True,
        statistic=None,
        expected=None,
        threshold=None,
        basis=0,
    )
    assert Observation(on=SPIKE_ON, count=40)

    with pytest.raises(ValueError):
        signals.record(
            db_session,
            signals.Raised(
                occurred_on=SPIKE_ON,
                syndrome=ALL_PRESENTATIONS,
                stream=ALL_SOURCES,
                detector=Detector.C2,
                score=unscored,
            ),
            definitions_version="test",
        )


# --- Reading them back ------------------------------------------------------------------


def test_signals_are_listed_most_recent_day_first(db_session):
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])
    write(db_session, *[event(SPIKE_ON + timedelta(days=1)) for _ in range(40)])
    signals.detect_over(db_session, starting=SPIKE_ON, ending=SPIKE_ON + timedelta(days=1))

    found = signals.signals(db_session, starting=SPIKE_ON, ending=SPIKE_ON + timedelta(days=7))

    assert found[0].occurred_on == SPIKE_ON + timedelta(days=1)
    assert {row.occurred_on for row in found} == {SPIKE_ON, SPIKE_ON + timedelta(days=1)}


def test_signals_can_be_narrowed_to_one_method(db_session):
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])
    signals.detect(db_session, on=SPIKE_ON)

    only = signals.signals(db_session, starting=SPIKE_ON, ending=SPIKE_ON, detector=Detector.C2, stream=ALL_SOURCES)

    assert [row.detector for row in only] == [Detector.C2.value]


def test_an_analyst_reads_the_signals_with_the_notice_attached(client, db_session, analyst):
    quiet_weeks(db_session, until=SPIKE_ON)
    write(db_session, *[event(SPIKE_ON) for _ in range(40)])
    signals.detect(db_session, on=SPIKE_ON)
    db_session.commit()

    response = client.get(
        f"{API}/surveillance/signals",
        params={"starting": SPIKE_ON.isoformat(), "ending": SPIKE_ON.isoformat()},
        headers=analyst,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert "not an outbreak" in body["notice"]
    assert body["items"]
    first = body["items"][0]
    assert first["observed"] == 40
    assert first["parameters"] and first["detector"] and first["expected"] is not None
    assert first["detected_at"]


def test_signals_are_not_readable_by_a_clinician_or_anonymously(client, staff):
    assert client.get(f"{API}/surveillance/signals").status_code == 401
    assert client.get(f"{API}/surveillance/signals", headers=staff["doctor"]).status_code == 403


def test_an_unknown_stream_is_refused(client, analyst):
    response = client.get(f"{API}/surveillance/signals", params={"stream": "guesswork"}, headers=analyst)

    assert response.status_code == 422
    assert "stream" in response.json()["detail"]


def test_an_unknown_syndrome_is_a_404(client, analyst):
    response = client.get(f"{API}/surveillance/signals", params={"syndrome": "plague"}, headers=analyst)

    assert response.status_code == 404


def test_the_batch_script_will_not_be_given_a_day_and_a_span_at_once():
    from scripts.detect import parse

    assert parse(["--on", "2027-01-01"]).on == date(2027, 1, 1)
    assert parse([]).on is None  # yesterday, the last complete day
    for wrong in (["--on", "2027-01-01", "--from", "2026-12-01", "--to", "2027-01-01"], ["--from", "2026-12-01"]):
        with pytest.raises(SystemExit):
            parse(wrong)

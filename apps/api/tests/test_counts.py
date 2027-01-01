"""Daily counts, and the suppression that stands between them and anybody reading them."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.models.assessment import UrgencyLevel
from app.models.surveillance import ALL_PRESENTATIONS, EventSource, SurveillanceEvent
from app.services import counts, surveillance
from app.services.counts import BELOW_MINIMUM, PROTECTS_ANOTHER, Dimension, Interval
from tests.clinic_support import API, bearer

MINIMUM = 5


def event(day: date, *, syndrome: str = ALL_PRESENTATIONS, district: str = "SW1", **extra) -> SurveillanceEvent:
    """One already-de-identified row, written straight in: these tests are about the counting."""
    return SurveillanceEvent(
        occurred_on=day,
        source=extra.pop("source", EventSource.ENCOUNTER),
        source_digest=uuid.uuid4().hex,
        syndrome=syndrome,
        age_band=extra.pop("age_band", "25-44"),
        district=district,
        sex=extra.pop("sex", "female"),
        urgency=extra.pop("urgency", None),
        definitions_version="test",
    )


def write(db, *events) -> None:
    for row in events:
        db.add(row)
    db.flush()


def counted(db, **overrides):
    arguments = {
        "syndrome": ALL_PRESENTATIONS,
        "starting": date(2027, 1, 1),
        "ending": date(2027, 1, 7),
        **overrides,
    }
    return counts.series(db, **arguments)


# --- The true series ------------------------------------------------------------------


def test_every_day_in_the_span_is_a_point_including_the_empty_ones(db_session):
    write(db_session, event(date(2027, 1, 3)), event(date(2027, 1, 3)))

    series = counted(db_session)

    assert [point.starting for point in series.points] == [date(2027, 1, day) for day in range(1, 8)]
    assert [point.total for point in series.points] == [0, 0, 2, 0, 0, 0, 0]
    assert series.total == 2


def test_a_day_outside_the_span_is_not_counted(db_session):
    write(db_session, event(date(2026, 12, 31)), event(date(2027, 1, 8)), event(date(2027, 1, 2)))

    assert counted(db_session).total == 1


def test_a_series_asks_for_one_syndrome_at_a_time(db_session):
    write(
        db_session,
        event(date(2027, 1, 2), syndrome="influenza_like_illness"),
        event(date(2027, 1, 2), syndrome="gastrointestinal"),
    )

    assert counted(db_session, syndrome="influenza_like_illness").total == 1


def test_the_two_sources_can_be_read_apart_or_together(db_session):
    write(
        db_session,
        event(date(2027, 1, 2), source=EventSource.TRIAGE, district="unknown"),
        event(date(2027, 1, 2), source=EventSource.ENCOUNTER),
    )

    assert counted(db_session).total == 2
    assert counted(db_session, source=EventSource.TRIAGE).total == 1
    assert counted(db_session, source=EventSource.ENCOUNTER).total == 1


def test_a_week_is_counted_from_the_first_day_asked_for(db_session):
    """Not from Monday: a leading part-week would show up as a drop that never happened."""
    write(
        db_session,
        event(date(2027, 1, 1)),
        event(date(2027, 1, 7)),
        event(date(2027, 1, 8)),
    )

    series = counts.series(
        db_session,
        starting=date(2027, 1, 1),
        ending=date(2027, 1, 14),
        interval=Interval.WEEK,
    )

    assert [point.starting for point in series.points] == [date(2027, 1, 1), date(2027, 1, 8)]
    assert [point.total for point in series.points] == [2, 1]


def test_a_dimension_gives_every_point_the_same_groups(db_session):
    write(
        db_session,
        event(date(2027, 1, 2), district="SW1"),
        event(date(2027, 1, 3), district="NE2"),
        event(date(2027, 1, 3), district="NE2"),
    )

    series = counted(db_session, dimension=Dimension.DISTRICT)

    assert series.points[1].by_group == {"NE2": 0, "SW1": 1}
    assert series.points[2].by_group == {"NE2": 2, "SW1": 0}
    assert series.points[0].by_group == {"NE2": 0, "SW1": 0}


def test_a_backwards_span_is_refused(db_session):
    with pytest.raises(ValueError):
        counts.series(db_session, starting=date(2027, 1, 7), ending=date(2027, 1, 1))


# --- Suppression ------------------------------------------------------------------


def published(series):
    return counts.suppress(series, minimum_count=MINIMUM)


def test_zero_is_published_because_nobody_came_is_not_a_secret(db_session):
    point = published(counted(db_session)).points[0]

    assert point.total.value == 0
    assert point.total.withheld is None


def test_a_count_below_the_minimum_is_withheld_with_its_reason(db_session):
    write(db_session, *[event(date(2027, 1, 2)) for _ in range(MINIMUM - 1)])

    series = published(counted(db_session))
    point = series.points[1]

    assert point.total.value is None
    assert point.total.withheld == BELOW_MINIMUM
    assert series.withheld == 1


def test_a_count_at_the_minimum_is_published(db_session):
    write(db_session, *[event(date(2027, 1, 2)) for _ in range(MINIMUM)])

    assert published(counted(db_session)).points[1].total.value == MINIMUM


def test_a_second_group_is_withheld_so_the_first_cannot_be_subtracted(db_session):
    """The rule that is usually missing: one blank beside a published total is not a blank."""
    write(
        db_session,
        *[event(date(2027, 1, 2), district="SW1") for _ in range(MINIMUM)],
        *[event(date(2027, 1, 2), district="NE2") for _ in range(MINIMUM + 2)],
        event(date(2027, 1, 2), district="W9"),
    )

    point = published(counted(db_session, dimension=Dimension.DISTRICT)).points[1]

    assert point.total.value == 2 * MINIMUM + 3
    assert point.by_group["W9"].withheld == BELOW_MINIMUM
    assert point.by_group["SW1"].withheld == PROTECTS_ANOTHER  # the smallest of the publishable ones
    assert point.by_group["NE2"].value == MINIMUM + 2


def test_two_small_groups_protect_each_other(db_session):
    write(
        db_session,
        *[event(date(2027, 1, 2), district="SW1") for _ in range(MINIMUM + 3)],
        event(date(2027, 1, 2), district="NE2"),
        event(date(2027, 1, 2), district="W9"),
    )

    point = published(counted(db_session, dimension=Dimension.DISTRICT)).points[1]

    assert point.by_group["SW1"].value == MINIMUM + 3
    assert [point.by_group[name].withheld for name in ("NE2", "W9")] == [BELOW_MINIMUM] * 2


def test_one_small_district_takes_the_total_with_it(db_session):
    """The total *is* the count when there is one district in it, so neither can be published."""
    write(db_session, *[event(date(2027, 1, 2), district="SW1") for _ in range(MINIMUM - 1)])

    point = published(counted(db_session, dimension=Dimension.DISTRICT)).points[1]

    assert point.by_group["SW1"].value is None
    assert point.total.value is None


def test_a_published_group_is_never_withheld_without_cause(db_session):
    write(
        db_session,
        *[event(date(2027, 1, 2), district="SW1") for _ in range(MINIMUM)],
        *[event(date(2027, 1, 2), district="NE2") for _ in range(MINIMUM)],
    )

    point = published(counted(db_session, dimension=Dimension.DISTRICT)).points[1]

    assert point.by_group["SW1"].value == MINIMUM
    assert point.by_group["NE2"].value == MINIMUM
    assert point.total.value == 2 * MINIMUM


def test_suppression_does_not_touch_the_series_it_was_given(db_session):
    """Detection runs on the true counts; suppression is a copy made for publication."""
    write(db_session, *[event(date(2027, 1, 2)) for _ in range(MINIMUM - 1)])

    series = counted(db_session)
    published(series)

    assert series.points[1].total == MINIMUM - 1


def test_a_week_hides_less_of_itself_than_its_days_do(db_session):
    """The utility cost of suppression, and the cheapest way of paying less of it."""
    for day in range(1, 8):
        write(db_session, *[event(date(2027, 1, day)) for _ in range(2)])

    daily = published(counts.series(db_session, starting=date(2027, 1, 1), ending=date(2027, 1, 7)))
    weekly = published(
        counts.series(db_session, starting=date(2027, 1, 1), ending=date(2027, 1, 7), interval=Interval.WEEK)
    )

    assert daily.withheld == 7
    assert weekly.withheld == 0
    assert weekly.points[0].total.value == 14


# --- Through the API ------------------------------------------------------------------


@pytest.fixture
def analyst(make_token):
    return bearer(make_token(roles=["public_health_analyst"], subject="kc-analyst"))


def test_an_analyst_reads_a_suppressed_series(client, db_session, analyst):
    write(db_session, *[event(date(2027, 1, 2)) for _ in range(MINIMUM + 1)], event(date(2027, 1, 3)))
    db_session.commit()

    response = client.get(
        f"{API}/surveillance/counts",
        params={"starting": "2027-01-01", "ending": "2027-01-07"},
        headers=analyst,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["minimum_count"] == MINIMUM
    assert body["definitions_version"]
    assert [point["total"]["value"] for point in body["points"]] == [0, MINIMUM + 1, None, 0, 0, 0, 0]
    assert body["points"][2]["total"]["withheld"] == BELOW_MINIMUM
    assert body["withheld"] == 1


def test_the_api_has_no_way_to_ask_for_the_true_counts(client, db_session, analyst):
    write(db_session, *[event(date(2027, 1, 2)) for _ in range(MINIMUM - 1)])
    db_session.commit()

    for attempt in ({"suppress": "false"}, {"minimum_count": "1"}, {"raw": "1"}):
        response = client.get(
            f"{API}/surveillance/counts",
            params={"starting": "2027-01-01", "ending": "2027-01-07", **attempt},
            headers=analyst,
        )
        assert response.status_code == 200
        assert response.json()["points"][1]["total"]["value"] is None


def test_a_clinician_cannot_read_surveillance(client, staff):
    for who in ("doctor", "reception"):
        assert client.get(f"{API}/surveillance/counts", headers=staff[who]).status_code == 403


def test_surveillance_is_not_public(client):
    assert client.get(f"{API}/surveillance/counts").status_code == 401


def test_an_unknown_syndrome_is_a_404_naming_the_definitions(client, analyst):
    response = client.get(f"{API}/surveillance/counts", params={"syndrome": "plague"}, headers=analyst)

    assert response.status_code == 404
    assert "plague" in response.json()["detail"]


def test_a_triage_series_cannot_be_asked_for_by_district(client, analyst):
    """It has none, and an endpoint that answers `unknown` to that invites a wrong map."""
    response = client.get(
        f"{API}/surveillance/counts",
        params={"source": "triage", "dimension": "district"},
        headers=analyst,
    )

    assert response.status_code == 422
    assert "district" in response.json()["detail"]


def test_a_span_longer_than_the_cap_is_refused(client, analyst):
    response = client.get(
        f"{API}/surveillance/counts",
        params={"starting": "2020-01-01", "ending": "2027-01-01"},
        headers=analyst,
    )

    assert response.status_code == 422


def test_the_definitions_behind_the_numbers_are_readable(client, analyst):
    response = client.get(f"{API}/surveillance/definitions", headers=analyst)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["minimum_count"] == MINIMUM
    assert body["age_bands"][-1].endswith("+")
    assert body["notice"]
    influenza = next(item for item in body["syndromes"] if item["key"] == "influenza_like_illness")
    assert influenza["icd10"]
    assert len(influenza["symptoms"]) >= 2  # a conjunction, not one list


def test_a_triage_counted_through_the_interview_reaches_the_series(client, db_session):
    """End to end on the early signal: no patient, no visit, and still a point on the curve."""
    surveillance.store(
        db_session,
        surveillance.count_triage(
            assessment_id=uuid.uuid4(),
            symptoms=["high_fever", "cough"],
            urgency=UrgencyLevel.SOON,
            on=date(2027, 1, 4),
        ),
    )

    series = counts.series(
        db_session,
        syndrome="influenza_like_illness",
        starting=date(2027, 1, 1),
        ending=date(2027, 1, 7),
        source=EventSource.TRIAGE,
        dimension=Dimension.URGENCY,
    )

    assert series.points[3].total == 1
    assert series.points[3].by_group == {"soon": 1}
    assert db_session.scalars(select(SurveillanceEvent.district)).first() == "unknown"

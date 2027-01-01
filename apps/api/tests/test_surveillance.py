"""Syndrome definitions, and the de-identified counts a visit or a triage turns into."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.models.assessment import UrgencyLevel
from app.models.surveillance import ALL_PRESENTATIONS, EventSource, SurveillanceEvent
from app.services import surveillance
from app.services.syndromes import UNKNOWN, SyndromeError, get_syndromes, load_syndromes
from tests.clinic_support import API, start

CATALOGUE = get_syndromes()


# --- The definitions ------------------------------------------------------------------


def test_the_file_loads_with_the_six_standard_syndromes():
    assert CATALOGUE.version
    assert CATALOGUE.notice
    assert "influenza_like_illness" in CATALOGUE.keys
    assert len(CATALOGUE.syndromes) >= 6
    for syndrome in CATALOGUE.syndromes:
        assert syndrome.label and syndrome.definition
        assert syndrome.clauses or syndrome.icd10


def test_a_clause_is_an_alternative_and_the_clauses_are_a_conjunction():
    """Influenza-like illness is fever AND (cough OR sore throat), not any one of the four."""
    assert CATALOGUE.of_symptoms({"high_fever"}) == ()
    assert CATALOGUE.of_symptoms({"cough"}) == ("acute_respiratory",)
    assert "influenza_like_illness" in CATALOGUE.of_symptoms({"high_fever", "cough"})
    assert "influenza_like_illness" in CATALOGUE.of_symptoms({"chills", "throat_irritation"})


def test_a_coded_visit_is_matched_by_the_start_of_its_code():
    assert CATALOGUE.of_codes(["J11.1"]) == ("influenza_like_illness",)
    assert CATALOGUE.of_codes(["A09"]) == ("gastrointestinal",)
    assert CATALOGUE.of_codes(["E11.9"]) == ()
    # The dot is not part of the comparison, and neither is the case.
    assert CATALOGUE.of_codes(["b152"]) == ("acute_jaundice",)


def test_age_is_reported_as_a_band_and_never_as_an_age():
    assert CATALOGUE.band(None) == UNKNOWN
    assert CATALOGUE.band(0) == "0-4"
    assert CATALOGUE.band(4) == "0-4"
    assert CATALOGUE.band(5) == "5-14"
    assert CATALOGUE.band(44) == "25-44"
    assert CATALOGUE.band(101) == "65+"


def test_a_location_is_narrowed_to_a_district_and_no_further():
    privacy = CATALOGUE.privacy
    assert privacy.district("SW1A 1AA", "London") == "SW1"
    assert privacy.district(None, "rivervale") == "Rivervale"
    assert privacy.district(None, None) == UNKNOWN
    assert privacy.minimum_count > 1


@pytest.mark.parametrize(
    ("broken", "says"),
    [
        ("version: ''", "version"),
        ("notice: ''", "notice"),
        ("symptoms:\n      - [not_a_symptom]", "no symptom is called"),
        ('icd10: ["nonsense"]', "not the start of an ICD-10 code"),
        ("age_bands: [3, 1]", "ascend"),
        ("minimum_count: 0", "suppresses nothing"),
    ],
)
def test_a_syndrome_file_that_cannot_be_trusted_stops_the_application(tmp_path, broken, says):
    """A syndrome matching nobody looks exactly like a quiet week, so it must not load at all."""
    good = """
version: "2027.01"
notice: "Teaching material."
age_bands: [0, 5]
privacy:
  minimum_count: 5
  postal_prefix_length: 3
syndromes:
  - key: influenza_like_illness
    label: Influenza-like illness
    definition: Fever with a cough.
    symptoms:
      - [high_fever]
    icd10: ["J11"]
"""
    field, _, value = broken.partition(":")
    lines = []
    for line in good.splitlines():
        stripped = line.strip()
        if stripped.startswith(f"{field}:"):
            lines.append(line[: len(line) - len(stripped)] + f"{field}:{value}")
        else:
            lines.append(line)
    path = tmp_path / "syndromes.yaml"
    path.write_text("\n".join(lines))

    with pytest.raises(SyndromeError) as error:
        load_syndromes(path)
    assert says in str(error.value)


def test_a_missing_file_is_an_error_and_not_an_empty_catalogue(tmp_path):
    with pytest.raises(SyndromeError):
        load_syndromes(tmp_path / "absent.yaml")


# --- What a presentation becomes ---------------------------------------------------------


def test_a_triage_is_counted_without_anybody_in_it():
    counted = surveillance.count_triage(
        assessment_id=uuid.uuid4(),
        symptoms=["high_fever", "cough"],
        urgency=UrgencyLevel.SOON,
        on=date(2027, 1, 4),
        age_years=37,
    )

    assert counted.source is EventSource.TRIAGE
    assert "influenza_like_illness" in counted.syndromes
    assert counted.age_band == "25-44"
    # An interview identifies nobody, so there is nothing to generalise: not a guess, unknown.
    assert counted.district == UNKNOWN and counted.sex == UNKNOWN
    assert counted.urgency is UrgencyLevel.SOON
    assert counted.definitions_version == CATALOGUE.version


def test_every_presentation_is_also_counted_as_one_presentation():
    """Rates need a denominator, and "somebody came in" is an indicator in its own right."""
    counted = surveillance.count_triage(
        assessment_id=uuid.uuid4(), symptoms=[], urgency=UrgencyLevel.ROUTINE, on=date(2027, 1, 4)
    )

    assert counted.syndromes == ()
    assert counted.rows == (ALL_PRESENTATIONS,)


def test_the_digest_is_one_way_and_stable():
    identifier = uuid.uuid4()
    assert surveillance.digest("encounter", identifier) == surveillance.digest("encounter", identifier)
    assert surveillance.digest("encounter", identifier) != surveillance.digest("triage", identifier)
    assert str(identifier) not in surveillance.digest("encounter", identifier)


def test_counting_the_same_presentation_twice_counts_it_once(db_session):
    counted = surveillance.count_triage(
        assessment_id=uuid.uuid4(),
        symptoms=["high_fever", "cough"],
        urgency=UrgencyLevel.SOON,
        on=date(2027, 1, 4),
    )

    assert surveillance.store(db_session, counted) == len(counted.rows)
    assert surveillance.store(db_session, counted) == 0
    stored = db_session.scalars(select(SurveillanceEvent)).all()
    assert sorted(row.syndrome for row in stored) == sorted(counted.rows)


# --- Through the clinic ------------------------------------------------------------------


def test_a_finished_visit_is_counted_by_what_the_doctor_coded(client, visit, staff, db_session):
    encounter_id = start(client, staff, visit)
    assert (
        client.post(
            f"{API}/encounters/{encounter_id}/diagnoses",
            json={"code": "J06.9", "rank": "primary"},
            headers=staff["doctor"],
        ).status_code
        == 201
    )

    assert (
        client.post(f"{API}/appointments/{visit['appointment']['id']}/complete", headers=staff["doctor"]).status_code
        == 200
    )

    rows = db_session.scalars(select(SurveillanceEvent)).all()
    assert {row.syndrome for row in rows} == {ALL_PRESENTATIONS, "acute_respiratory"}
    counted = next(row for row in rows if row.syndrome == "acute_respiratory")
    assert counted.source == EventSource.ENCOUNTER
    assert counted.age_band == "45-64"  # born 1980, counted in 2030
    assert counted.urgency is None
    # Nothing in the row points back at the patient.
    assert visit["patient"]["id"] not in counted.source_digest
    assert counted.district  # recorded, and never more precise than a district


def test_an_uncoded_visit_still_counts_as_a_presentation(client, visit, staff, db_session):
    start(client, staff, visit)

    assert (
        client.post(f"{API}/appointments/{visit['appointment']['id']}/complete", headers=staff["doctor"]).status_code
        == 200
    )

    rows = db_session.scalars(select(SurveillanceEvent)).all()
    assert [row.syndrome for row in rows] == [ALL_PRESENTATIONS]

"""Seed and symptom catalogue import tests."""

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models.clinical_knowledge import Condition, Symptom
from app.models.identity import Role
from scripts.import_symptom_catalog import ImportValidationError, import_symptom_catalog_data
from scripts.seed_database import seed_roles


def test_seed_script_is_idempotent(db_session):
    first = seed_roles(db_session)
    db_session.commit()
    second = seed_roles(db_session)
    assert first.created == 6
    assert second.skipped == 6
    assert db_session.scalar(select(func.count()).select_from(Role)) == 6


def write_fixture(directory: Path, malformed: bool = False) -> None:
    files = {
        "Symptom-severity.csv": "Symptom,weight\nitching,1\nskin_rash,3\n",
        "symtoms_df.csv": ",Disease,Symptom_1,Symptom_2,Symptom_3,Symptom_4\n0,Fungal infection,itching, skin_rash,,\n",
        "description.csv": "Disease,Description\nFungal infection,A fungal condition.\n",
        "precautions_df.csv": (
            ",Disease,Precaution_1,Precaution_2,Precaution_3,Precaution_4\n"
            "0,Fungal infection,keep dry,consult clinician,,\n"
        ),
        "medications.csv": "Disease,Medication\nFungal infection,\"['Antifungal Cream']\"\n",
        "diets.csv": "Disease,Diet\nFungal infection,\"['Balanced Diet']\"\n",
        "workout_df.csv": ",Unnamed: 0,disease,workout\n0,0,Fungal infection,Light activity\n",
    }
    if malformed:
        files["medications.csv"] = "Disease,Medication\nFungal infection,not-a-list\n"
    for name, content in files.items():
        (directory / name).write_text(content, encoding="utf-8")


def test_csv_import_is_idempotent(db_session, tmp_path):
    write_fixture(tmp_path)
    first = import_symptom_catalog_data(db_session, tmp_path)
    db_session.commit()
    second = import_symptom_catalog_data(db_session, tmp_path)
    assert first.created["conditions"] == 1
    assert db_session.scalar(select(func.count()).select_from(Condition)) == 1
    assert db_session.scalar(select(func.count()).select_from(Symptom)) == 2
    assert not second.created


def test_invalid_csv_rows_are_reported(db_session, tmp_path):
    write_fixture(tmp_path, malformed=True)
    with pytest.raises(ImportValidationError, match="medications.csv:2"):
        import_symptom_catalog_data(db_session, tmp_path)


def test_demo_clinic_seed_is_idempotent(db_session):
    from datetime import date

    from app.models.clinic import Appointment, Practitioner, PractitionerSchedule
    from app.models.identity import PatientProfile
    from scripts.seed_demo_clinic import seed

    weekday = date(2030, 1, 7)  # a Monday
    first = seed(db_session, today=weekday)
    db_session.commit()
    second = seed(db_session, today=weekday)
    db_session.commit()
    assert first == {"departments": 4, "practitioners": 5, "schedules": 40, "patients": 12, "appointments": 6}
    assert set(second.values()) == {0}
    assert db_session.scalar(select(func.count()).select_from(Practitioner)) == 5
    assert db_session.scalar(select(func.count()).select_from(PractitionerSchedule)) == 40
    assert db_session.scalar(select(func.count()).select_from(PatientProfile)) == 12
    assert db_session.scalar(select(func.count()).select_from(Appointment)) == 6
    assert seed(db_session, today=date(2030, 1, 12))["appointments"] == 0  # Saturday: closed

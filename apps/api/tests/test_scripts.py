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
    assert first == {
        "departments": 4,
        "practitioners": 5,
        "schedules": 40,
        "patients": 12,
        "appointments": 6,
        "visits": 0,  # no ICD-10-CM codes loaded, so no clinical history
    }
    assert set(second.values()) == {0}
    assert db_session.scalar(select(func.count()).select_from(Practitioner)) == 5
    assert db_session.scalar(select(func.count()).select_from(PractitionerSchedule)) == 40
    assert db_session.scalar(select(func.count()).select_from(PatientProfile)) == 12
    assert db_session.scalar(select(func.count()).select_from(Appointment)) == 6
    assert seed(db_session, today=date(2030, 1, 12))["appointments"] == 0  # Saturday: closed


def test_demo_clinic_seed_builds_a_clinical_history(db_session):
    from datetime import date

    from app.core.config import get_settings
    from app.models.clinic import Appointment
    from app.models.clinical import Encounter, EncounterStatus, News2Risk, VitalSigns
    from app.models.identity import PatientProfile
    from app.schemas.medication import PrescriptionDraft
    from app.services import clinical, clinical_views, prescribing
    from app.services.formulary import get_formulary
    from scripts.import_icd10 import import_icd10
    from scripts.seed_demo_clinic import seed

    settings = get_settings()
    import_icd10(db_session, settings.ICD10_DATA_PATH, settings.ICD10_RELEASE, settings.ICD10_COMMON_CODES_PATH)
    counts = seed(db_session, today=date(2030, 1, 7))
    db_session.commit()
    assert (counts["appointments"], counts["visits"]) == (6, 6)
    assert seed(db_session, today=date(2030, 1, 7))["visits"] == 0

    aisha = db_session.scalar(select(PatientProfile).where(PatientProfile.medical_record_number == "CS-DEMO-0001"))
    summary = clinical_views.summary(db_session, aisha)
    assert [p.code for p in summary.problems] == ["J45.20"]  # the cold resolved with its visit
    assert [(a.substance, a.drug_class) for a in summary.allergies.allergies] == [("Penicillin", "penicillin")]
    assert [m.drug_code for m in summary.medications] == ["salbutamol"]
    kinds = {event.kind for event in clinical_views.timeline(db_session, aisha).events}
    assert {"encounter", "vitals", "diagnosis", "note", "allergy"} <= kinds

    kwame = db_session.scalar(select(PatientProfile).where(PatientProfile.medical_record_number == "CS-DEMO-0004"))
    assert sorted(p.code for p in clinical.problem_list(db_session, kwame.id)) == ["E11.9", "I10"]  # I10 listed once
    ibrahim = db_session.scalar(select(PatientProfile).where(PatientProfile.medical_record_number == "CS-DEMO-0012"))
    codeine = clinical.active_allergies(db_session, ibrahim.id)[0]
    assert (codeine.drug_code, codeine.drug_class) == ("codeine", None)  # the drug, not every opioid

    # The demo's prescribing story: Tomás, in consultation today, takes simvastatin.
    tomas = db_session.scalar(select(PatientProfile).where(PatientProfile.medical_record_number == "CS-DEMO-0002"))
    cough = PrescriptionDraft(drug_code="clarithromycin", strength="500 mg", form="tablet", dose="1",
                              frequency="twice a day")  # fmt: skip
    result = prescribing.check(db_session, get_formulary(), tomas.id, cough)
    assert result.blocked and result.alerts[0].rule == "simvastatin-clarithromycin"

    # Ibrahim's unreviewed potassium is critical, so his results head the doctor's worklist.
    worklist = clinical_views.lab_worklist(db_session)
    assert [entry.medical_record_number for entry in worklist] == ["CS-DEMO-0012"]
    assert worklist[0].order.has_critical_result
    assert [(r.analyte_name, r.flag.value) for r in worklist[0].order.results][0] == ("Potassium", "critical_high")

    # Today's board: the consultation in progress has an open visit, the urgent patient a high NEWS2.
    in_progress = db_session.scalars(select(Encounter).where(Encounter.status == EncounterStatus.IN_PROGRESS)).all()
    assert len(in_progress) == 1
    fatima = db_session.scalar(select(PatientProfile).where(PatientProfile.medical_record_number == "CS-DEMO-0005"))
    triage = db_session.scalar(select(VitalSigns).where(VitalSigns.patient_id == fatima.id))
    assert (triage.news2_score, triage.news2_risk) == (8, News2Risk.HIGH)
    assert db_session.scalar(select(func.count()).select_from(Appointment)) == 12  # 6 today, 6 in the past

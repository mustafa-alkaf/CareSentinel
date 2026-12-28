"""Opt-in PostgreSQL integration safety checks."""

import os

import pytest
from sqlalchemy.engine import make_url


def postgres_test_url() -> str:
    value = os.getenv("TEST_DATABASE_URL", "")
    if not value:
        pytest.skip("TEST_DATABASE_URL is not configured")
    url = make_url(value)
    if url.get_backend_name() != "postgresql" or "test" not in (url.database or "").lower():
        pytest.fail(
            "Refusing destructive integration tests: TEST_DATABASE_URL must be PostgreSQL and name a test database"
        )
    return value


@pytest.mark.postgres
def test_postgres_database_is_explicitly_isolated():
    assert "test" in (make_url(postgres_test_url()).database or "").lower()


@pytest.fixture
def pg_session():
    """A session on the migrated PostgreSQL test database whose work is always rolled back."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    engine = create_engine(postgres_test_url())
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    with engine.connect() as connection:
        transaction = connection.begin()
        current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if current != head:
            pytest.fail(f"Run `alembic upgrade head` on the test database first (at {current}, head is {head})")
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()
    engine.dispose()


@pytest.mark.postgres
def test_partial_unique_indexes_hold_on_postgres(pg_session):
    import uuid
    from datetime import UTC, datetime, timedelta

    from sqlalchemy.exc import IntegrityError

    from app.models.clinic import Appointment, AppointmentSource, AppointmentStatus, Department, Practitioner
    from app.models.clinical import Diagnosis, DiagnosisRank, Encounter, Icd10Code
    from app.models.identity import PatientProfile

    suffix = uuid.uuid4().hex[:8]
    department = Department(code=f"PG{suffix}".upper(), name="Integration")
    patient = PatientProfile(medical_record_number=f"PG-{suffix}", given_name="Test", family_name="Patient")
    pg_session.add_all([department, patient])
    pg_session.flush()
    doctor = Practitioner(
        department_id=department.id, role="doctor", given_name="A", family_name="B", email=f"{suffix}@example.com"
    )
    pg_session.add(doctor)
    pg_session.flush()
    start = datetime(2031, 1, 6, 9, tzinfo=UTC)

    def appointment(status=AppointmentStatus.BOOKED):
        return Appointment(
            patient_id=patient.id,
            practitioner_id=doctor.id,
            start_at=start,
            end_at=start + timedelta(minutes=30),
            source=AppointmentSource.RECEPTION,
            status=status,
        )

    first = appointment()
    pg_session.add(first)
    pg_session.flush()
    with pytest.raises(IntegrityError), pg_session.begin_nested():
        pg_session.add(appointment())  # the same doctor and time
    with pg_session.begin_nested():
        pg_session.add(appointment(AppointmentStatus.CANCELLED))  # cancelled ones do not hold the slot

    code = pg_session.get(Icd10Code, "I10") or Icd10Code(
        code="I10", billable=True, short_description="Hypertension", long_description="Hypertension", release="test"
    )
    pg_session.add(code)
    encounter = Encounter(patient_id=patient.id, appointment_id=first.id, practitioner_id=doctor.id, started_at=start)
    pg_session.add(encounter)
    pg_session.flush()

    def primary():
        return Diagnosis(
            patient_id=patient.id,
            encounter_id=encounter.id,
            code="I10",
            description="Hypertension",
            rank=DiagnosisRank.PRIMARY,
            recorded_at=start,
        )

    with pg_session.begin_nested():
        pg_session.add(primary())
    with pytest.raises(IntegrityError), pg_session.begin_nested():
        pg_session.add(primary())

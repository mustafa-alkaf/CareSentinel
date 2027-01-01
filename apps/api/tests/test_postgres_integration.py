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


@pytest.mark.postgres
def test_vectors_are_stored_in_pgvector_and_ranked_the_same_way_by_both_engines(pg_session):
    """The index ranks in the application; PostgreSQL can rank the same vectors with `<=>`.

    Those two have to agree, or an answer shown to a clinician would differ from the one an
    experiment measured. This checks three things at once: the column really is pgvector and not a
    string that happens to hold brackets, a vector survives the round trip, and ordering by
    cosine distance in SQL produces exactly the order the in-process cosine does.
    """
    from sqlalchemy import Float, bindparam, select, text

    from app.db.types import EmbeddingVector
    from app.knowledge.index import KnowledgeIndex
    from app.models.knowledge import KnowledgeChunk

    assert pg_session.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar_one_or_none(), (
        "the vector extension is not installed on the test database"
    )
    column = pg_session.execute(
        text(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'knowledge_chunks'::regclass AND attname = 'embedding'"
        )
    ).scalar_one()
    assert column == "vector"

    vectors = {
        "drug:a": (0.9, 0.1, 0.0),
        "drug:b": (0.1, 0.9, 0.2),
        "drug:c": (0.0, 0.2, 0.98),
        "drug:d": (0.6, 0.6, 0.0),
    }
    for reference, vector in vectors.items():
        pg_session.add(
            KnowledgeChunk(
                corpus_version="pgtest",
                reference=reference,
                kind="drug",
                source_id=reference.split(":")[1],
                title=reference,
                body="body",
                path="data/test.json",
                source_version="1",
                origin="",
                tags_json=[],
                content_sha256="0" * 64,
                embedding_model="pgtest-embed",
                embedding_backend="pgtest",
                dimensions=3,
                embedding=vector,
            )
        )
    pg_session.flush()

    stored = (
        pg_session.execute(
            select(KnowledgeChunk).where(KnowledgeChunk.corpus_version == "pgtest").order_by(KnowledgeChunk.reference)
        )
        .scalars()
        .all()
    )
    assert [chunk.embedding for chunk in stored] == [vectors[chunk.reference] for chunk in stored]

    query = (0.8, 0.3, 0.1)
    in_sql = (
        pg_session.execute(
            select(KnowledgeChunk.reference)
            .where(KnowledgeChunk.corpus_version == "pgtest")
            .order_by(
                KnowledgeChunk.embedding.op("<=>", return_type=Float)(
                    bindparam("query", value=query, type_=EmbeddingVector())
                ),
                KnowledgeChunk.reference,
            )
        )
        .scalars()
        .all()
    )

    index = KnowledgeIndex.of(
        corpus_version="pgtest",
        embedding_model="pgtest-embed",
        embedding_backend="pgtest",
        dimensions=3,
        passages=[_pg_passage(chunk.reference) for chunk in stored],
        vectors=[chunk.embedding for chunk in stored],
    )
    in_python = [
        reference
        for reference, _ in sorted(
            (
                (stored[position].reference, score)
                for position, score in index._cosines(query, range(len(stored))).items()
            ),
            key=lambda pair: (-pair[1], pair[0]),
        )
    ]

    assert in_sql == in_python


def _pg_passage(reference: str):
    from app.knowledge.corpus import Passage

    kind, _, source_id = reference.partition(":")
    return Passage(
        kind=kind, source_id=source_id, title=reference, body="body", path="data/test.json", source_version="1"
    )

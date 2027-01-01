"""Session lifecycle and schema metadata tests."""

import os

from app.db import session as session_module
from app.db.base import Base


def test_session_dependency_cleanup(monkeypatch):
    class FakeSession:
        rolled_back = False
        closed = False

        def in_transaction(self):
            return True

        def rollback(self):
            self.rolled_back = True

        def close(self):
            self.closed = True

    fake = FakeSession()
    monkeypatch.setattr(session_module, "SessionLocal", lambda: fake)
    dependency = session_module.get_db()
    assert next(dependency) is fake
    dependency.close()
    assert fake.rolled_back
    assert fake.closed


def test_model_metadata_loads():
    required = {
        "roles",
        "users",
        "user_roles",
        "patient_profiles",
        "symptoms",
        "conditions",
        "condition_symptoms",
        "condition_precautions",
        "medication_knowledge",
        "condition_medications",
        "diet_recommendations",
        "workout_recommendations",
        "assessments",
        "assessment_symptoms",
        "prediction_results",
        "prediction_candidates",
        "triage_results",
        "dataset_versions",
        "model_versions",
        "inference_logs",
        "llm_calls",
        "knowledge_chunks",
        "consents",
        "audit_events",
        "condition_aliases",
        "departments",
        "practitioners",
        "practitioner_schedules",
        "appointments",
        "icd10_codes",
        "encounters",
        "vital_signs",
        "clinical_notes",
        "diagnoses",
        "allergies",
        "emergency_access_grants",
        "prescriptions",
        "prescription_alerts",
        "lab_orders",
        "lab_results",
        "surveillance_events",
        "outbreak_signals",
    }
    assert required == set(Base.metadata.tables)


def test_required_unique_constraints_exist():
    # Link tables are unique through their composite primary keys.
    def primary_key(name: str) -> tuple[str, ...]:
        return tuple(column.name for column in Base.metadata.tables[name].primary_key.columns)

    assert primary_key("condition_medications") == ("condition_id", "medication_id", "relationship_type")
    assert primary_key("condition_symptoms") == ("condition_id", "symptom_id")
    assert primary_key("user_roles") == ("user_id", "role_id")
    assert Base.metadata.tables["users"].c.email.unique
    assert Base.metadata.tables["symptoms"].c.normalized_name.unique


def test_migrated_schema_accepts_the_demo_data(tmp_path):
    """Build the schema from the migrations (not the models) and load real data into it.

    The other tests create tables from the models, so they cannot catch a migration whose
    defaults or constraints only work on one database, such as a PostgreSQL-only `now()`.
    """
    import os
    import subprocess
    import sys
    from datetime import date
    from pathlib import Path

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from scripts.import_icd10 import import_icd10
    from scripts.import_symptom_catalog import import_symptom_catalog_data
    from scripts.seed_database import seed_roles
    from scripts.seed_demo_clinic import seed

    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    api_root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=api_root,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        capture_output=True,
    )
    settings = get_settings()
    engine = create_engine(url)
    with Session(engine) as session:
        seed_roles(session)
        import_symptom_catalog_data(session)
        import_icd10(session, settings.ICD10_DATA_PATH, settings.ICD10_RELEASE, settings.ICD10_COMMON_CODES_PATH)
        counts = seed(session, today=date(2030, 1, 7))
        session.commit()
    engine.dispose()
    assert counts["visits"] == 6


def test_migrations_build_a_schema_the_application_can_write_to(tmp_path):
    """Run the migrations on SQLite and insert the rows the assistant writes on every call.

    The tests above build their schema from the models, which is not the schema a deployment
    runs: Alembic writes the DDL, and a server default spelled as raw SQL compiles on PostgreSQL
    and fails on SQLite. That is how `llm_calls.created_at DEFAULT now()` reached the end-to-end
    environment, where it turned every assistant call into a 500. Writing one row through the
    migrated schema is the check that was missing.
    """
    import subprocess
    import sys
    from pathlib import Path

    import sqlalchemy as sa

    database = tmp_path / "migrated.db"
    root = Path(__file__).resolve().parents[1]
    environment = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{database}",
        "SECRET_KEY": "a-test-secret-key-that-is-long-enough",
    }
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr

    engine = sa.create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO llm_calls (id, task, model, backend, succeeded, duration_ms, attempts, metadata_json) "
                "VALUES ('row', 'triage_explanation', 'stub', 'stub', 1, 1.5, 1, '{}')"
            )
        )
        written = connection.execute(sa.text("SELECT created_at FROM llm_calls")).scalar_one()
        # Same check for the surveillance tables, whose timestamps have the same default.
        connection.execute(
            sa.text(
                "INSERT INTO surveillance_events "
                "(id, occurred_on, source, source_digest, syndrome, age_band, district, sex, definitions_version) "
                "VALUES ('event', '2027-01-01', 'encounter', 'digest', 'all_presentations', '25-44', 'SW1', "
                "'female', 'test')"
            )
        )
        connection.execute(
            sa.text(
                "INSERT INTO outbreak_signals "
                "(id, occurred_on, syndrome, stream, detector, observed, expected, threshold, statistic, "
                "parameters, definitions_version) "
                "VALUES ('signal', '2027-01-01', 'all_presentations', 'all', 'c2', 40, 4.0, 7.0, 36.0, "
                "'baseline=7,lag=2,deviations=3.0', 'test')"
            )
        )
        counted = connection.execute(sa.text("SELECT created_at FROM surveillance_events")).scalar_one()
        raised = connection.execute(sa.text("SELECT detected_at FROM outbreak_signals")).scalar_one()
    engine.dispose()
    assert written is not None
    assert counted is not None and raised is not None


def test_the_pool_is_sized_for_a_real_database_and_left_alone_for_the_in_memory_one():
    """SQLite in memory is one connection by definition; SQLAlchemy refuses sizing arguments for it.

    The tests run on that database, so if the sizing were passed unconditionally every test in the
    suite would fail at import — which is how this was found.
    """
    sizing = session_module.POOL_SIZING
    if session_module._SINGLE_CONNECTION:
        assert sizing == {}
    else:
        assert set(sizing) == {"pool_size", "max_overflow", "pool_timeout"}
        assert sizing["max_overflow"] >= sizing["pool_size"]

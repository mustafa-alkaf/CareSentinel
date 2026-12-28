"""Session lifecycle and schema metadata tests."""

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
        "consents",
        "audit_events",
        "condition_aliases",
        "departments",
        "practitioners",
        "practitioner_schedules",
        "appointments",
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

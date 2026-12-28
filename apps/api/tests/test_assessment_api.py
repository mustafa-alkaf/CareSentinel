"""Persisted assessment API tests."""

from scripts.import_symptom_catalog import import_symptom_catalog_data


def test_success_partial_duplicate_and_reload(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    response = client.post(
        "/api/v1/assessments/predict",
        json={
            "symptoms": ["itching", "skin rash", "itching", "unsupported term"],
            "session_identifier": "test-session",
            "disclaimer_acknowledged": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result_status"] == "partial_match"
    assert body["unknown_symptoms"] == ["unsupported term"]
    assert body["duplicate_symptoms"] == ["itching"]
    assert "probability" not in body
    loaded = client.get(f"/api/v1/assessments/{body['assessment_id']}/result")
    assert loaded.status_code == 200
    assert loaded.json()["raw_model_label"] == body["raw_model_label"]
    assert loaded.json()["duplicate_symptoms"] == ["itching"]


def test_validation_unknown_and_missing(client, db_session):
    assert (
        client.post(
            "/api/v1/assessments/predict", json={"symptoms": ["itching"], "disclaimer_acknowledged": False}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/assessments/predict", json={"symptoms": ["not-real"], "disclaimer_acknowledged": True}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/assessments/00000000-0000-0000-0000-000000000000").status_code == 404

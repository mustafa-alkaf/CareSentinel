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


def test_a_single_fever_is_refused_rather_than_answered(client, db_session):
    """The reported bug: one symptom used to produce a confident, unrelated diagnosis."""
    import_symptom_catalog_data(db_session)
    db_session.commit()
    response = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["high_fever"], "disclaimer_acknowledged": True},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result_status"] == "not_enough_information"
    assert body["enough_information"] is False
    assert body["predicted_condition"] is None
    assert body["condition_details"] is None
    assert body["ranking_notice"]
    # A refusal has to be a next step, not a dead end.
    assert body["ask_about"]
    assert all(item["question"] for item in body["ask_about"])


def test_enough_findings_produce_a_ranked_differential(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    response = client.post(
        "/api/v1/assessments/predict",
        json={
            "symptoms": ["high_fever", "cough", "sore_throat"],
            "disclaimer_acknowledged": True,
        },
    )
    body = response.json()
    assert body["enough_information"] is True
    differential = body["differential"]
    assert len(differential) >= 2
    assert [item["rank"] for item in differential] == list(range(1, len(differential) + 1))
    probabilities = [item["probability"] for item in differential]
    assert probabilities == sorted(probabilities, reverse=True)
    assert all(0.0 <= value <= 1.0 for value in probabilities)
    # Every candidate says where it is known from and what argued for it.
    assert all(item["sources"] for item in differential)
    assert differential[0]["supported_by"]
    # A respiratory picture should not be answered with a skin condition.
    assert "fungal" not in differential[0]["condition"].lower()


def test_reloading_an_assessment_replays_its_differential(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    created = client.post(
        "/api/v1/assessments/predict",
        json={
            "symptoms": ["chest_pain", "breathlessness", "coughing_blood"],
            "disclaimer_acknowledged": True,
        },
    ).json()
    loaded = client.get(f"/api/v1/assessments/{created['assessment_id']}/result").json()
    assert loaded["differential"] == created["differential"]
    assert loaded["enough_information"] == created["enough_information"]
    assert loaded["ranking_notice"] == created["ranking_notice"]
    assert loaded["ask_about"] == created["ask_about"]


def test_a_refusal_survives_being_read_back(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    created = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["fatigue"], "disclaimer_acknowledged": True},
    ).json()
    loaded = client.get(f"/api/v1/assessments/{created['assessment_id']}/result").json()
    assert loaded["enough_information"] is False
    assert loaded["predicted_condition"] is None
    assert loaded["condition_details"] is None
    assert loaded["ask_about"]


def test_the_ranked_candidates_the_catalogue_knows_are_stored_as_rows(client, db_session):
    """The differential is an audit record, not only a response body."""
    from uuid import UUID

    from sqlalchemy import select

    from app.models.assessment import PredictionCandidate, PredictionResult

    import_symptom_catalog_data(db_session)
    db_session.commit()
    created = client.post(
        "/api/v1/assessments/predict",
        json={
            "symptoms": ["high_fever", "cough", "sore_throat"],
            "disclaimer_acknowledged": True,
        },
    ).json()
    result = db_session.scalar(
        select(PredictionResult).where(PredictionResult.assessment_id == UUID(created["assessment_id"]))
    )
    assert result is not None
    rows = db_session.scalars(
        select(PredictionCandidate)
        .where(PredictionCandidate.prediction_result_id == result.id)
        .order_by(PredictionCandidate.rank)
    ).all()
    assert rows, "no candidate in that differential was recognised by the catalogue"
    # Conditions the catalogue has never heard of are dropped, so the ranks are renumbered and
    # stay contiguous rather than leaving a hole where a knowledge-base-only condition was.
    assert [row.rank for row in rows] == list(range(1, len(rows) + 1))
    assert all(row.probability is not None for row in rows)
    assert any(row.explanation and row.explanation.startswith("Supported by ") for row in rows)


def test_the_reported_condition_is_the_ranking_leader_not_the_classifier(client, db_session):
    """The classifier answered AIDS for a fever; it no longer decides what anybody is told."""
    import_symptom_catalog_data(db_session)
    db_session.commit()
    body = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["high_fever", "cough"], "disclaimer_acknowledged": True},
    ).json()
    assert body["enough_information"] is True
    assert body["differential"]
    assert body["predicted_condition"] == body["differential"][0]["condition"]
    # The baseline is still recorded, because every published number is measured against it —
    # it is just no longer the answer.
    assert body["raw_model_label"]
    if body["raw_model_label"] != body["differential"][0]["condition"]:
        assert body["predicted_condition"] != body["raw_model_label"]


def test_a_finding_only_the_knowledge_base_knows_is_not_called_unsupported(client, db_session):
    """`sore_throat` is a finding in the knowledge base and not a column in the legacy vocabulary."""
    import_symptom_catalog_data(db_session)
    db_session.commit()
    body = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["high_fever", "cough", "sore_throat"], "disclaimer_acknowledged": True},
    ).json()
    assert "sore_throat" not in body["unknown_symptoms"]
    assert body["result_status"] != "partial_match"
    # And it is reported as used, because the ranking did use it.
    assert any("sore throat" in name for name in body["recognized_symptoms"])
    assert any("sore throat" in item["supported_by"] for item in body["differential"])


def test_a_word_no_source_knows_is_still_reported_as_unsupported(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    body = client.post(
        "/api/v1/assessments/predict",
        json={
            "symptoms": ["high_fever", "cough", "sore_throat", "wibble"],
            "disclaimer_acknowledged": True,
        },
    ).json()
    assert body["unknown_symptoms"] == ["wibble"]
    assert body["result_status"] == "partial_match"


def test_a_finding_the_classifier_has_no_column_for_is_still_answered(client, db_session):
    """Plain `fever` is a knowledge-base finding and not one of the classifier's 132 columns.

    Letting the classifier's vocabulary reject the request would mean the knowledge base never got
    to answer at all — which for this input is the difference between a refusal with questions and
    a 422.
    """
    import_symptom_catalog_data(db_session)
    db_session.commit()
    response = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["fever"], "disclaimer_acknowledged": True},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["unknown_symptoms"] == []
    assert body["enough_information"] is False
    assert body["ask_about"]
    # The baseline took no part, and says so rather than leaving a blank.
    assert body["raw_model_label"] is None
    assert body["model"]["version"] == "none"


def test_a_request_nothing_at_all_recognises_is_still_refused(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    response = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["wibble", "flimflam"], "disclaimer_acknowledged": True},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["result_status"] == "no_recognized_symptoms"


def test_duplicates_are_reported_without_the_classifier(client, db_session):
    import_symptom_catalog_data(db_session)
    db_session.commit()
    body = client.post(
        "/api/v1/assessments/predict",
        json={"symptoms": ["fever", "cough", "fever"], "disclaimer_acknowledged": True},
    ).json()
    assert body["duplicate_symptoms"] == ["fever"]
    assert body["unknown_symptoms"] == []

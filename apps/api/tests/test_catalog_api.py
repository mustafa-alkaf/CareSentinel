"""Read API behavior tests."""

from app.models.clinical_knowledge import Condition, ConditionAlias, ConditionPrecaution, ReviewStatus, Symptom


def seed(db_session):
    symptom = Symptom(code="itching", name="itching", normalized_name="itching", aliases=["itch"], is_active=True)
    condition = Condition(
        code="peptic_ulcer_disease",
        name="Peptic ulcer disease",
        normalized_name="peptic ulcer disease",
        description="Sores in the digestive lining.",
        review_status=ReviewStatus.DRAFT,
        is_active=True,
    )
    db_session.add_all([symptom, condition])
    db_session.flush()
    db_session.add_all(
        [
            ConditionAlias(
                condition_id=condition.id,
                alias="Peptic ulcer diseae",
                normalized_alias="peptic ulcer diseae",
                source="fixture",
                reason="typo",
                is_active=True,
            ),
            ConditionPrecaution(condition_id=condition.id, instruction="Second", position=2),
            ConditionPrecaution(condition_id=condition.id, instruction="First", position=1),
        ]
    )
    db_session.commit()
    return condition


def test_symptom_listing_search_and_pagination(client, db_session):
    seed(db_session)
    response = client.get("/api/v1/symptoms?search=itch&limit=1&offset=0")
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["aliases"] == ["itch"]


def test_conditions_and_ordered_detail(client, db_session):
    condition = seed(db_session)
    listing = client.get("/api/v1/conditions?review_status=draft")
    assert listing.status_code == 200
    detail = client.get(f"/api/v1/conditions/{condition.id}")
    assert detail.status_code == 200
    assert detail.json()["aliases"] == ["Peptic ulcer diseae"]
    assert [x["text"] for x in detail.json()["precautions"]] == ["First", "Second"]


def test_missing_condition_and_invalid_pagination(client):
    assert client.get("/api/v1/conditions/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/api/v1/symptoms?limit=0").status_code == 422


def test_platform_metadata(client):
    response = client.get("/api/v1/platform")
    assert response.status_code == 200
    assert "DATABASE_URL" not in response.text
    assert response.json()["api_version"] == "0.1.0"

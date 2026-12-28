"""API readiness behavior tests."""

from app.api.routes import health as health_module


def test_root_endpoint(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["version"] == "0.1.0"


def test_healthy_database_response(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "CareSentinel API",
        "database": "connected",
        "version": "0.1.0",
    }


def test_unavailable_database_response(client, monkeypatch):
    monkeypatch.setattr(health_module, "database_is_ready", lambda _: False)
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"
    assert "url" not in response.text.lower()
    assert "password" not in response.text.lower()

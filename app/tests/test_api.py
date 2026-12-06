from fastapi.testclient import TestClient

from main import app

client = TestClient(app)
VALID_BODY = {"name": "Example", "url": "https://example.com"}


def test_create_target_without_api_key_is_rejected(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")

    response = client.post("/api/targets", json=VALID_BODY)

    assert response.status_code == 401


def test_create_target_with_wrong_api_key_is_rejected(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")

    response = client.post("/api/targets", json=VALID_BODY, headers={"X-API-Key": "wrong"})

    assert response.status_code == 401


def test_api_closed_when_server_key_not_configured(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)

    response = client.post("/api/targets", json=VALID_BODY, headers={"X-API-Key": "anything"})

    assert response.status_code == 401


def test_invalid_url_is_rejected(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")

    response = client.post("/api/targets", json={"name": "x", "url": "not-a-url"},
                           headers={"X-API-Key": "test-key"})

    assert response.status_code == 422

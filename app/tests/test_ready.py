from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_readyz_returns_503_when_database_unreachable(monkeypatch):
    # 1 numaralı portta Postgres yok → bağlantı anında reddedilir
    monkeypatch.setenv("DATABASE_URL", "postgresql://x:x@127.0.0.1:1/x")

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_readyz_returns_503_when_config_missing(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["reason"] == "RuntimeError"

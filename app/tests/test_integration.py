"""End-to-end tests against a real Postgres.

Skipped unless TEST_DATABASE_URL points at a disposable database. In CI it is
a Postgres service container; the tables are emptied before each test.
"""
import os

import pytest
from fastapi.testclient import TestClient

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

API_KEY = "integration-key"
HEADERS = {"X-API-Key": API_KEY}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", TEST_DB)
    monkeypatch.setenv("API_KEY", API_KEY)

    import migrate
    from db import get_connection
    from main import app

    migrate.main()
    with get_connection() as conn:
        conn.execute("TRUNCATE targets RESTART IDENTITY CASCADE")
    return TestClient(app)


def test_readyz_is_ready_with_a_database(client):
    assert client.get("/readyz").status_code == 200


def test_target_lifecycle(client):
    body = {"name": "Example", "url": "https://example.com"}

    created = client.post("/api/targets", json=body, headers=HEADERS)
    duplicate = client.post("/api/targets", json=body, headers=HEADERS)
    listed = client.get("/api/targets").json()
    deleted = client.delete(f"/api/targets/{created.json()['id']}", headers=HEADERS)
    deleted_again = client.delete(f"/api/targets/{created.json()['id']}", headers=HEADERS)

    assert created.status_code == 201
    assert duplicate.status_code == 409
    assert [t["url"] for t in listed] == ["https://example.com/"]
    assert deleted.status_code == 204
    assert deleted_again.status_code == 404


def test_worker_round_shows_up_on_status_page(client, monkeypatch):
    import worker

    client.post("/api/targets", json={"name": "Up", "url": "https://up.example"},
                headers=HEADERS)
    client.post("/api/targets", json={"name": "Down", "url": "https://down.example"},
                headers=HEADERS)
    fake = {
        "https://up.example/": {"status_code": 200, "latency_ms": 12, "ok": True,
                                "error": None},
        "https://down.example/": {"status_code": 503, "latency_ms": 40, "ok": False,
                                  "error": None},
    }
    monkeypatch.setattr(worker, "check_url", lambda url: fake[url])

    assert worker.run_once() == 2

    status = {t["name"]: t for t in client.get("/api/status").json()}
    assert status["Up"]["ok"] is True and status["Up"]["uptime_pct"] == 100
    assert status["Down"]["ok"] is False and status["Down"]["status_code"] == 503
    page = client.get("/")
    assert page.status_code == 200
    assert "Down" in page.text

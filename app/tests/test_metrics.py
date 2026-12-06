from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

import worker
from main import app

client = TestClient(app)


def sample(name, labels):
    return REGISTRY.get_sample_value(name, labels) or 0


def test_requests_are_counted_by_route_template():
    labels = {"method": "GET", "route": "/healthz", "status": "200"}
    before = sample("uptime_http_requests_total", labels)

    client.get("/healthz")

    assert sample("uptime_http_requests_total", labels) == before + 1


def test_unknown_paths_do_not_create_new_series():
    client.get("/does-not-exist-123")

    labels = {"method": "GET", "route": "unmatched", "status": "404"}
    assert sample("uptime_http_requests_total", labels) >= 1
    assert REGISTRY.get_sample_value(
        "uptime_http_requests_total",
        {"method": "GET", "route": "/does-not-exist-123", "status": "404"}) is None


def test_worker_records_target_state():
    result = {"ok": False, "latency_ms": 120, "status_code": 500, "error": None}
    worker.record_result("demo", result)

    assert sample("uptime_target_up", {"target": "demo"}) == 0
    assert sample("uptime_checks_total", {"target": "demo", "result": "fail"}) >= 1


def test_api_process_does_not_export_worker_metrics():
    import subprocess
    import sys

    code = ("import main; from prometheus_client import generate_latest; "
            "print(generate_latest().decode())")
    # A fresh interpreter, so the registry only holds what importing main.py registers.
    output = subprocess.run([sys.executable, "-c", code], capture_output=True,  # noqa: S603
                            text=True, check=True).stdout

    assert "uptime_http_requests_total" in output
    assert "uptime_worker_last_round_timestamp_seconds" not in output

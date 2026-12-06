"""Prometheus metrics shared by the API and the worker.

Metrics are served on a separate port (METRICS_PORT, default 9100) so that
/metrics is never reachable through the public Ingress.
"""
import os

from prometheus_client import Counter, Gauge, Histogram, start_http_server

# --- API ---
HTTP_REQUESTS = Counter(
    "uptime_http_requests_total", "HTTP requests handled by the API",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "uptime_http_request_duration_seconds", "API request latency",
    ["method", "route"],
)

# --- Worker ---
CHECKS = Counter(
    "uptime_checks_total", "URL checks performed by the worker",
    ["target", "result"],
)
CHECK_LATENCY = Histogram(
    "uptime_check_duration_seconds", "Latency of a single URL check",
    ["target"],
    buckets=(0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
TARGET_UP = Gauge(
    "uptime_target_up", "1 if the last check of the target succeeded, else 0",
    ["target"],
)
LAST_ROUND = Gauge(
    "uptime_worker_last_round_timestamp_seconds",
    "Unix time of the last worker round that finished without an error",
)
ROUND_FAILURES = Counter(
    "uptime_worker_round_failures_total", "Worker rounds that raised an error",
)


def start_metrics_server() -> None:
    port = int(os.environ.get("METRICS_PORT", "9100"))
    start_http_server(port)

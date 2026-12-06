"""Prometheus helpers shared by the API and the worker.

Each process defines its own metrics in its own module (main.py / worker.py).
If both were defined here, the API would also export worker metrics with a
value of 0 and alerts such as "worker stale" would fire for API pods.

Metrics are served on a separate port (METRICS_PORT, default 9100) so that
/metrics is never reachable through the public Ingress.
"""
import os

from prometheus_client import start_http_server


def start_metrics_server() -> None:
    port = int(os.environ.get("METRICS_PORT", "9100"))
    start_http_server(port)

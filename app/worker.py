import logging
import os
import time
import urllib.error
import urllib.request

from prometheus_client import Counter, Gauge, Histogram

from db import get_connection
from metrics import start_metrics_server

INTERVAL = int(os.environ.get("CHECK_INTERVAL_SECONDS", "60"))
TIMEOUT = float(os.environ.get("CHECK_TIMEOUT_SECONDS", "10"))

log = logging.getLogger("worker")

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
_reported_targets: set[str] = set()


def check_url(url: str) -> dict:
    """Tek bir URL'ye istek atar, sonucu sözlük olarak döner. Asla exception fırlatmaz."""
    # urllib also understands file:// and ftp://. The API only accepts http(s),
    # but the worker must not trust what is in the database either.
    if not url.startswith(("http://", "https://")):
        return {"status_code": None, "latency_ms": 0, "ok": False, "error": "unsupported scheme"}
    start = time.perf_counter()
    status_code, error = None, None
    try:
        request = urllib.request.Request(  # noqa: S310 - scheme checked above
            url, headers={"User-Agent": "uptime-platform/0.2.2"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            status_code = response.status
    except urllib.error.HTTPError as exc:
        status_code = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        error = str(exc)[:200]
    latency_ms = int((time.perf_counter() - start) * 1000)
    ok = status_code is not None and 200 <= status_code < 400
    return {"status_code": status_code, "latency_ms": latency_ms, "ok": ok, "error": error}


def record_result(target: str, result: dict) -> None:
    CHECKS.labels(target, "ok" if result["ok"] else "fail").inc()
    CHECK_LATENCY.labels(target).observe(result["latency_ms"] / 1000)
    TARGET_UP.labels(target).set(1 if result["ok"] else 0)


def run_once() -> int:
    with get_connection() as conn:
        targets = conn.execute("SELECT id, url FROM targets ORDER BY id").fetchall()

    # The URL is the metric label because it is unique in the schema (names are not).
    # Deleted targets must disappear from the gauge instead of reporting a stale value.
    current = {url for _, url in targets}
    for url in _reported_targets - current:
        TARGET_UP.remove(url)
    _reported_targets.intersection_update(current)

    for target_id, url in targets:
        result = check_url(url)
        record_result(url, result)
        _reported_targets.add(url)
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO checks (target_id, status_code, latency_ms, ok, error) "
                "VALUES (%s, %s, %s, %s, %s)",
                (target_id, result["status_code"], result["latency_ms"], result["ok"],
                 result["error"]),
            )
        log.info("checked url=%s ok=%s code=%s latency_ms=%s",
                 url, result["ok"], result["status_code"], result["latency_ms"])
    return len(targets)


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    start_metrics_server()
    log.info("worker started interval=%ss timeout=%ss", INTERVAL, TIMEOUT)
    while True:
        started = time.monotonic()
        try:
            count = run_once()
            LAST_ROUND.set_to_current_time()
            log.info("round finished targets=%d", count)
        except Exception:
            ROUND_FAILURES.inc()
            log.exception("round failed")
        time.sleep(max(0, INTERVAL - (time.monotonic() - started)))


if __name__ == "__main__":
    main()

import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from prometheus_client import Counter, Histogram
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, HttpUrl

from db import get_connection
from metrics import start_metrics_server

APP_VERSION = "0.2.2"

HTTP_REQUESTS = Counter(
    "uptime_http_requests_total", "HTTP requests handled by the API",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "uptime_http_request_duration_seconds", "API request latency",
    ["method", "route"],
)



@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("METRICS_PORT"):
        start_metrics_server()
    yield


app = FastAPI(title="Uptime Platform", version=APP_VERSION, lifespan=lifespan)
templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))

STATUS_QUERY = """
SELECT t.id, t.name, t.url,
       last.ok, last.status_code, last.latency_ms, last.checked_at,
       stats.uptime_pct
FROM targets t
LEFT JOIN LATERAL (
    SELECT ok, status_code, latency_ms, checked_at
    FROM checks
    WHERE target_id = t.id
    ORDER BY checked_at DESC
    LIMIT 1
) last ON true
LEFT JOIN LATERAL (
    SELECT round(100.0 * avg(ok::int), 2) AS uptime_pct
    FROM checks
    WHERE target_id = t.id AND checked_at > now() - interval '24 hours'
) stats ON true
ORDER BY t.id
"""


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        # Use the route template (/api/targets/{target_id}), not the raw path,
        # so every id does not become a new time series.
        route = request.scope.get("route")
        path = route.path if route else "unmatched"
        HTTP_REQUESTS.labels(request.method, path, str(status_code)).inc()
        HTTP_LATENCY.labels(request.method, path).observe(time.perf_counter() - started)


class TargetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: HttpUrl


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = os.environ.get("API_KEY")
    if not expected or not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="invalid or missing API key")


def fetch_status() -> list[dict]:
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(STATUS_QUERY)
        return cur.fetchall()


@app.get("/healthz")
def healthz():
    """Liveness: süreç ayakta mı? Bağımlılıkları kontrol ETMEZ."""
    return {"status": "ok", "version": APP_VERSION}


@app.get("/readyz")
def readyz(response: Response):
    """Readiness: istek almaya hazır mıyım? Veritabanını KONTROL EDER."""
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")
    except (psycopg.Error, RuntimeError) as exc:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "reason": type(exc).__name__}
    return {"status": "ready"}


@app.get("/api/targets")
def list_targets():
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT id, name, url, created_at FROM targets ORDER BY id")
        return cur.fetchall()


@app.post("/api/targets", status_code=status.HTTP_201_CREATED,
          dependencies=[Depends(require_api_key)])
def create_target(target: TargetIn):
    try:
        with get_connection() as conn:
            row = conn.execute(
                "INSERT INTO targets (name, url) VALUES (%s, %s) RETURNING id",
                (target.name, str(target.url)),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="url already monitored") from None
    return {"id": row[0], "name": target.name, "url": str(target.url)}


@app.delete("/api/targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT,
            dependencies=[Depends(require_api_key)])
def delete_target(target_id: int):
    with get_connection() as conn:
        deleted = conn.execute("DELETE FROM targets WHERE id = %s", (target_id,)).rowcount
    if deleted == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="target not found")


@app.get("/api/status")
def api_status():
    return fetch_status()


@app.get("/", response_class=HTMLResponse)
def status_page(request: Request):
    return templates.TemplateResponse(request, "status.html", {"targets": fetch_status()})

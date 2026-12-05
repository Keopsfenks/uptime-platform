import psycopg
from fastapi import FastAPI, Response, status

from db import get_connection

APP_VERSION = "0.1.0"

app = FastAPI(title="Uptime Platform", version=APP_VERSION)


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
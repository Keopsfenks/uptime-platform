from fastapi import FastAPI

APP_VERSION = "0.1.0"

app = FastAPI(title="Uptime Platform", version=APP_VERSION)


@app.get("/healthz")
def healthz():
    """Liveness: süreç ayakta mı? Bağımlılıkları kontrol ETMEZ."""
    return {"status": "ok", "version": APP_VERSION}
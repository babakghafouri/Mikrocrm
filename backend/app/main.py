import os
import psycopg
from fastapi import FastAPI, HTTPException
app = FastAPI(title="MikroCRM", version="0.1.0")
@app.get("/api/health")
def health():
    return {"status": "ok"}
@app.get("/api/ready")
def ready():
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except (KeyError, psycopg.Error):
        raise HTTPException(503, "Database unavailable")
    return {"status": "ready"}

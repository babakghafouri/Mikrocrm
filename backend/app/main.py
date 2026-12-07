import os
from contextlib import asynccontextmanager
import psycopg
from fastapi import FastAPI, HTTPException
from app.core import router, initialize
from app.router_api import api as router_api
@asynccontextmanager
async def lifespan(app):
    if os.environ.get("DATABASE_URL"):
        initialize()
    yield
app = FastAPI(title="MikroCRM", version="0.3.0", lifespan=lifespan)
app.include_router(router)
app.include_router(router_api)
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

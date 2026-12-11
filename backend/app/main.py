import os
from contextlib import asynccontextmanager
import psycopg
from fastapi import FastAPI, HTTPException
from app.core import router, initialize
from app.router_api import api as router_api
from app.router_inventory import api as inventory_api, initialize_inventory
from app.auth import router as auth_router, bootstrap_admin, initialize_security_audit
from app.business_api import api as business_api, initialize_business
@asynccontextmanager
async def lifespan(app):
    if os.environ.get("DATABASE_URL"):
        initialize()
        initialize_inventory()
        initialize_business()
        initialize_security_audit()
        bootstrap_admin()
    yield
app = FastAPI(title="MikroCRM", version="0.5.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(router)
app.include_router(router_api)
app.include_router(inventory_api)
app.include_router(business_api)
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

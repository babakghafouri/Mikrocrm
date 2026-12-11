import os
import secrets
from contextlib import contextmanager
from typing import Annotated
import psycopg
from psycopg.rows import dict_row
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

def authorize(authorization: Annotated[str | None, Header()] = None):
    token = (authorization or "").removeprefix("Bearer ").strip()
    legacy = os.environ.get("CRM_ADMIN_TOKEN", "")
    if len(legacy) >= 32 and secrets.compare_digest(token, legacy):
        return {"role": "admin", "username": "legacy-admin"}
    from app.auth import decode_token
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(401, "Unauthorized")
    with db() as conn:
        user = conn.execute("SELECT id,username,role,is_active,token_version FROM crm_users WHERE id=%s", (int(payload["sub"]),)).fetchone()
    if not user or not user["is_active"] or payload.get("ver",0) != user["token_version"]:
        raise HTTPException(401, "Unauthorized")
    return user

def require_roles(*roles):
    def dependency(user=Depends(authorize)):
        if user["role"] not in roles:
            raise HTTPException(403, "Insufficient role")
        return user
    return dependency

router = APIRouter(prefix="/api/crm", dependencies=[Depends(authorize)])

SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_users (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 username text NOT NULL UNIQUE,
 password_hash text NOT NULL,
 role text NOT NULL CHECK (role IN ('admin','manager','sales','support','reseller')),
 is_active boolean NOT NULL DEFAULT true,
 token_version bigint NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE crm_users ADD COLUMN IF NOT EXISTS token_version bigint NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS crm_customers (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL, phone text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS crm_plans (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL, profile text NOT NULL,
 price bigint NOT NULL CHECK (price >= 0),
 duration_days integer NOT NULL CHECK (duration_days > 0)
);
CREATE TABLE IF NOT EXISTS crm_sales (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 customer_id bigint NOT NULL REFERENCES crm_customers(id),
 plan_id bigint NOT NULL REFERENCES crm_plans(id),
 amount bigint NOT NULL CHECK (amount >= 0),
 paid bigint NOT NULL CHECK (paid >= 0 AND paid <= amount),
 idempotency_key text NOT NULL UNIQUE,
 status text NOT NULL DEFAULT 'pending_provisioning',
 created_at timestamptz NOT NULL DEFAULT now()
);
"""

@contextmanager
def db():
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5) as conn:
        yield conn

def initialize():
    with db() as conn:
        conn.execute(SCHEMA)

class Customer(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    phone: str = Field(default="", max_length=40)

class Plan(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    profile: str = Field(min_length=1, max_length=120)
    price: int = Field(ge=0, le=10**14)
    duration_days: int = Field(gt=0, le=3650)

class Sale(BaseModel):
    customer_id: int = Field(gt=0)
    plan_id: int = Field(gt=0)
    paid: int = Field(ge=0, le=10**14)
    idempotency_key: str = Field(min_length=16, max_length=100)

@router.get("/customers", dependencies=[Depends(require_roles("admin","manager","sales","support","reseller"))])
def customers(actor=Depends(authorize)):
    with db() as conn:
        if actor["role"] == "reseller":
            reseller = conn.execute("SELECT id FROM crm_resellers WHERE user_id=%s AND is_active=true", (actor["id"],)).fetchone()
            if not reseller:
                raise HTTPException(403, "Reseller account is not active")
            return conn.execute("SELECT * FROM crm_customers WHERE reseller_id=%s ORDER BY id DESC LIMIT 500", (reseller["id"],)).fetchall()
        return conn.execute("SELECT * FROM crm_customers ORDER BY id DESC LIMIT 500").fetchall()

@router.post("/customers", status_code=201, dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def add_customer(body: Customer, actor=Depends(authorize)):
    with db() as conn:
        reseller_id = None
        if actor["role"] == "reseller":
            reseller = conn.execute("SELECT id FROM crm_resellers WHERE user_id=%s AND is_active=true", (actor["id"],)).fetchone()
            if not reseller:
                raise HTTPException(403, "Reseller account is not active")
            reseller_id = reseller["id"]
        return conn.execute("INSERT INTO crm_customers(name,phone,reseller_id) VALUES (%s,%s,%s) RETURNING *", (body.name,body.phone,reseller_id)).fetchone()

@router.get("/plans", dependencies=[Depends(require_roles("admin","manager","sales","support","reseller"))])
def plans():
    with db() as conn:
        return conn.execute("SELECT * FROM crm_plans ORDER BY id DESC LIMIT 500").fetchall()

@router.post("/plans", status_code=201, dependencies=[Depends(require_roles("admin","manager"))])
def add_plan(body: Plan):
    with db() as conn:
        return conn.execute("INSERT INTO crm_plans(name,profile,price,duration_days) VALUES (%s,%s,%s,%s) RETURNING *", (body.name,body.profile,body.price,body.duration_days)).fetchone()

@router.get("/sales", dependencies=[Depends(require_roles("admin","manager","sales"))])
def sales():
    with db() as conn:
        return conn.execute("SELECT * FROM crm_sales ORDER BY id DESC LIMIT 500").fetchall()

@router.post("/sales", dependencies=[Depends(require_roles("admin","manager","sales"))])
def add_sale(body: Sale):
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)", (body.idempotency_key,))
        old = conn.execute("SELECT * FROM crm_sales WHERE idempotency_key=%s", (body.idempotency_key,)).fetchone()
        if old:
            if (old["customer_id"], old["plan_id"], old["paid"]) != (body.customer_id, body.plan_id, body.paid):
                raise HTTPException(409, "Idempotency key conflict")
            return old
        plan = conn.execute("SELECT price FROM crm_plans WHERE id=%s", (body.plan_id,)).fetchone()
        customer = conn.execute("SELECT id FROM crm_customers WHERE id=%s", (body.customer_id,)).fetchone()
        if not plan or not customer:
            raise HTTPException(404, "Customer or plan not found")
        if body.paid > plan["price"]:
            raise HTTPException(422, "Payment exceeds price")
        return conn.execute("INSERT INTO crm_sales(customer_id,plan_id,amount,paid,idempotency_key) VALUES (%s,%s,%s,%s,%s) RETURNING *", (body.customer_id,body.plan_id,plan["price"],body.paid,body.idempotency_key)).fetchone()

@router.get("/summary", dependencies=[Depends(require_roles("admin","manager"))])
def summary():
    with db() as conn:
        return conn.execute("SELECT count(*) AS sales, coalesce(sum(amount),0) AS total, coalesce(sum(paid),0) AS received, coalesce(sum(amount-paid),0) AS debt FROM crm_sales").fetchone()

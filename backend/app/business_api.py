"""Business workflows: plans, manual sales, subscriptions, resellers and accounting."""
from datetime import date
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, SecretStr

from app.core import db, require_roles
from app.auth import hash_password
from app.router_inventory import UserCreate as RouterUserCreate, get_inventory_row, router_client, user_manager_error

api = APIRouter(prefix="/api/crm/business", tags=["business"])

SCHEMA = """
ALTER TABLE crm_users DROP CONSTRAINT IF EXISTS crm_users_role_check;
ALTER TABLE crm_users ADD CONSTRAINT crm_users_role_check
 CHECK (role IN ('admin','manager','sales','support','reseller'));
ALTER TABLE crm_plans ADD COLUMN IF NOT EXISTS router_id text;
ALTER TABLE crm_plans ADD COLUMN IF NOT EXISTS currency text NOT NULL DEFAULT 'IRR';
ALTER TABLE crm_plans ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true;
CREATE TABLE IF NOT EXISTS crm_resellers (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 user_id bigint NOT NULL UNIQUE REFERENCES crm_users(id) ON DELETE RESTRICT,
 name text NOT NULL,
 phone text NOT NULL DEFAULT '',
 commission_bps integer NOT NULL DEFAULT 0 CHECK (commission_bps BETWEEN 0 AND 5000),
 wallet_currency text NOT NULL DEFAULT 'IRR',
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE crm_resellers ADD COLUMN IF NOT EXISTS wallet_currency text NOT NULL DEFAULT 'IRR';
ALTER TABLE crm_customers ADD COLUMN IF NOT EXISTS reseller_id bigint REFERENCES crm_resellers(id);
CREATE TABLE IF NOT EXISTS crm_reseller_ledger (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 reseller_id bigint NOT NULL REFERENCES crm_resellers(id),
 delta bigint NOT NULL CHECK (delta <> 0),
 entry_type text NOT NULL CHECK (entry_type IN ('credit','sale_debit','commission','adjustment')),
 description text NOT NULL DEFAULT '',
 sale_id bigint REFERENCES crm_sales(id),
 idempotency_key text UNIQUE,
 created_by text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS reseller_id bigint REFERENCES crm_resellers(id);
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS router_id text;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS router_username text;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS wallet_charged boolean NOT NULL DEFAULT false;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS last_error text NOT NULL DEFAULT '';
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS initial_paid bigint NOT NULL DEFAULT 0;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS provision_attempts integer NOT NULL DEFAULT 0;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS profile_name text;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS plan_name text;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS duration_days integer;
ALTER TABLE crm_sales ADD COLUMN IF NOT EXISTS currency text NOT NULL DEFAULT 'IRR';
UPDATE crm_sales s SET profile_name=p.profile,plan_name=p.name,duration_days=p.duration_days,currency=p.currency,
 router_id=COALESCE(s.router_id,p.router_id)
 FROM crm_plans p WHERE p.id=s.plan_id AND s.profile_name IS NULL;
CREATE TABLE IF NOT EXISTS crm_payments (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 sale_id bigint NOT NULL REFERENCES crm_sales(id),
 amount bigint NOT NULL CHECK (amount > 0),
 method text NOT NULL CHECK (method IN ('cash','pos','bank_transfer','manual','reseller_wallet')),
 reference text NOT NULL DEFAULT '',
 idempotency_key text NOT NULL UNIQUE,
 received_by text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS crm_subscriptions (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 sale_id bigint NOT NULL UNIQUE REFERENCES crm_sales(id),
 router_id text NOT NULL REFERENCES crm_router_inventory(id),
 router_username text NOT NULL,
 profile_name text NOT NULL,
 assignment_id text NOT NULL DEFAULT '',
 state text NOT NULL DEFAULT 'running',
 router_end_time text NOT NULL DEFAULT '',
 last_synced_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS crm_business_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 actor text NOT NULL,
 action text NOT NULL,
 entity_type text NOT NULL,
 entity_id text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
"""

def initialize_business():
    with db() as conn:
        conn.execute(SCHEMA)

def audit(conn, actor, action, entity_type, entity_id):
    conn.execute(
        "INSERT INTO crm_business_audit(actor,action,entity_type,entity_id) VALUES (%s,%s,%s,%s)",
        (actor, action, entity_type, str(entity_id)),
    )

class PlanCreate(BaseModel):
    router_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    profile: str = Field(min_length=1, max_length=128)
    price: int = Field(gt=0, le=10**14)
    duration_days: int = Field(gt=0, le=3650)
    currency: str = Field(default="IRR", pattern=r"^[A-Z]{3}$")

class PlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    profile: str | None = Field(default=None, min_length=1, max_length=128)
    price: int | None = Field(default=None, ge=0, le=10**14)
    duration_days: int | None = Field(default=None, gt=0, le=3650)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    is_active: bool | None = None

class ResellerCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: SecretStr
    name: str = Field(min_length=1, max_length=150)
    phone: str = Field(default="", max_length=40)
    commission_bps: int = Field(default=0, ge=0, le=5000)
    wallet_currency: str = Field(default="IRR", pattern=r"^[A-Z]{3}$")

class CreditInput(BaseModel):
    amount: int = Field(gt=0, le=10**14)
    description: str = Field(default="شارژ اعتبار نماینده", max_length=255)
    idempotency_key: str = Field(min_length=16, max_length=100)

class SaleCreate(BaseModel):
    customer_id: int = Field(gt=0)
    plan_id: int = Field(gt=0)
    router_username: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.@-]+$")
    paid: int = Field(default=0, ge=0, le=10**14)
    reseller_id: int | None = Field(default=None, gt=0)
    idempotency_key: str = Field(min_length=16, max_length=100)

class PaymentCreate(BaseModel):
    amount: int = Field(gt=0, le=10**14)
    method: str = Field(default="manual", pattern=r"^(cash|pos|bank_transfer|manual)$")
    reference: str = Field(default="", max_length=120)
    idempotency_key: str = Field(min_length=16, max_length=100)

class RenewalCreate(BaseModel):
    paid: int = Field(default=0, ge=0, le=10**14)
    idempotency_key: str = Field(min_length=16, max_length=100)

def _yes(value):
    return str(value).strip().lower() in ("yes","true","1")

def _plan_profile_exists(router_id, profile_name):
    row = get_inventory_row(router_id)
    with router_client(row) as client:
        settings = client.settings()
        if isinstance(settings,list) and settings:
            settings = settings[0]
        if not isinstance(settings,dict) or not _yes(settings.get("enabled")):
            raise HTTPException(409, "Enable User Manager on the router before creating a sales plan")
        if not _yes(settings.get("use-profiles")):
            raise HTTPException(409, "Enable User Manager use-profiles before creating a sales plan")
        profiles = client.profiles()
    if not isinstance(profiles, list) or not any(isinstance(p, dict) and p.get("name") == profile_name for p in profiles):
        raise HTTPException(422, "Selected User Manager profile does not exist on this router")

def _reseller_for_actor(actor):
    with db() as conn:
        row = conn.execute(
            "SELECT id,name,phone,commission_bps,wallet_currency,is_active FROM crm_resellers WHERE user_id=%s",
            (actor["id"],),
        ).fetchone()
    if not row or not row["is_active"]:
        raise HTTPException(403, "Reseller account is not active")
    return row

def _sale_view(conn, sale_id):
    return conn.execute(
        """SELECT s.*, c.name AS customer_name, r.name AS reseller_name
           FROM crm_sales s
           JOIN crm_customers c ON c.id=s.customer_id
           LEFT JOIN crm_resellers r ON r.id=s.reseller_id
           WHERE s.id=%s""",
        (sale_id,),
    ).fetchone()

@api.get("/plans", dependencies=[Depends(require_roles("admin","manager","sales","support","reseller"))])
def list_plans(actor=Depends(require_roles("admin","manager","sales","support","reseller"))):
    with db() as conn:
        return conn.execute(
            "SELECT id,router_id,name,profile,price,duration_days,currency,is_active FROM crm_plans ORDER BY id DESC LIMIT 500"
        ).fetchall()

@api.post("/plans", status_code=201, dependencies=[Depends(require_roles("admin","manager"))])
def create_plan(body: PlanCreate, actor=Depends(require_roles("admin","manager"))):
    _plan_profile_exists(body.router_id, body.profile)
    with db() as conn:
        row = conn.execute(
            """INSERT INTO crm_plans(router_id,name,profile,price,duration_days,currency)
               VALUES (%s,%s,%s,%s,%s,%s)
               RETURNING id,router_id,name,profile,price,duration_days,currency,is_active""",
            (body.router_id,body.name,body.profile,body.price,body.duration_days,body.currency),
        ).fetchone()
        audit(conn, actor["username"], "plan_create", "plan", row["id"])
        return row

@api.patch("/plans/{plan_id}", dependencies=[Depends(require_roles("admin","manager"))])
def update_plan(plan_id: int, body: PlanUpdate, actor=Depends(require_roles("admin","manager"))):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "No plan changes supplied")
    with db() as conn:
        old = conn.execute("SELECT * FROM crm_plans WHERE id=%s", (plan_id,)).fetchone()
        if not old:
            raise HTTPException(404, "Plan not found")
        if "profile" in changes:
            if not old["router_id"]:
                raise HTTPException(409, "Plan is not linked to a router")
            _plan_profile_exists(old["router_id"], changes["profile"])
        mapping = {"name":"name","profile":"profile","price":"price","duration_days":"duration_days","currency":"currency","is_active":"is_active"}
        assignments = ", ".join(f"{mapping[k]}=%s" for k in changes)
        values = list(changes.values()) + [plan_id]
        row = conn.execute(
            f"UPDATE crm_plans SET {assignments} WHERE id=%s RETURNING id,router_id,name,profile,price,duration_days,currency,is_active",
            values,
        ).fetchone()
        audit(conn, actor["username"], "plan_update", "plan", plan_id)
        return row

@api.post("/plans/{plan_id}/users", status_code=201, dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def create_plan_user(plan_id: int, body: RouterUserCreate, actor=Depends(require_roles("admin","manager","sales","reseller"))):
    with db() as conn:
        plan = conn.execute(
            "SELECT id,router_id,profile,currency FROM crm_plans WHERE id=%s AND is_active=true",
            (plan_id,),
        ).fetchone()
    if not plan:
        raise HTTPException(404, "Active plan not found")
    if actor["role"] == "reseller":
        reseller = _reseller_for_actor(actor)
        if reseller["wallet_currency"] != plan["currency"]:
            raise HTTPException(409, "Plan currency does not match the reseller wallet currency")
    router = get_inventory_row(plan["router_id"])
    payload = {"name":body.name,"password":body.password.get_secret_value(),
               "group":body.group,"shared-users":body.shared_users,"comment":body.comment}
    try:
        with router_client(router) as client:
            settings = client.settings()
            if isinstance(settings,list) and settings:
                settings = settings[0]
            if not isinstance(settings,dict) or not _yes(settings.get("enabled")):
                raise HTTPException(409, "User Manager is disabled on the router")
            if not _yes(settings.get("use-profiles")):
                raise HTTPException(409, "User Manager profile mode is disabled on the router")
            profiles = client.profiles()
            if not isinstance(profiles,list) or not any(isinstance(profile,dict) and profile.get("name")==plan["profile"] for profile in profiles):
                raise HTTPException(409, "The selected User Manager profile no longer exists on the router")
            users = client.users()
            if any(isinstance(user,dict) and user.get("name")==body.name for user in users):
                raise HTTPException(409, "User Manager username already exists on this router")
            client.create_user(payload)
    except (httpx.HTTPError,ValueError) as exc:
        user_manager_error(exc)
    with db() as conn:
        audit(conn,actor["username"],"user_create","router_user",router["id"]+":"+body.name)
    return {"created":True,"username":body.name,"plan_id":plan_id,"router_id":router["id"]}

@api.delete("/plans/{plan_id}", dependencies=[Depends(require_roles("admin","manager"))])
def delete_plan(plan_id: int, actor=Depends(require_roles("admin","manager"))):
    with db() as conn:
        if conn.execute("SELECT 1 FROM crm_sales WHERE plan_id=%s LIMIT 1", (plan_id,)).fetchone():
            raise HTTPException(409, "Plan has sales history; deactivate it instead")
        row = conn.execute("DELETE FROM crm_plans WHERE id=%s RETURNING id", (plan_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Plan not found")
        audit(conn, actor["username"], "plan_delete", "plan", plan_id)
    return {"deleted": True}

@api.get("/resellers", dependencies=[Depends(require_roles("admin","manager"))])
def list_resellers():
    with db() as conn:
        return conn.execute(
            """SELECT r.id,r.user_id,r.name,r.phone,r.commission_bps,r.is_active,
                      u.username,COALESCE(sum(l.delta),0) AS balance
               FROM crm_resellers r JOIN crm_users u ON u.id=r.user_id
               LEFT JOIN crm_reseller_ledger l ON l.reseller_id=r.id
               GROUP BY r.id,u.username ORDER BY r.id DESC"""
        ).fetchall()

@api.post("/resellers", status_code=201, dependencies=[Depends(require_roles("admin","manager"))])
def create_reseller(body: ResellerCreate, actor=Depends(require_roles("admin","manager"))):
    from app.auth import hash_password
    password = body.password.get_secret_value()
    try:
        password_hash = hash_password(password)
    except ValueError:
        raise HTTPException(422, "Reseller password must contain 14 to 256 characters") from None
    with db() as conn:
        try:
            user = conn.execute(
                "INSERT INTO crm_users(username,password_hash,role) VALUES (%s,%s,'reseller') RETURNING id,username",
                (body.username.strip().lower(), password_hash),
            ).fetchone()
        except Exception as exc:
            if getattr(exc, "sqlstate", None) == "23505":
                raise HTTPException(409, "Username already exists") from None
            raise
        reseller = conn.execute(
            """INSERT INTO crm_resellers(user_id,name,phone,commission_bps,wallet_currency)
               VALUES (%s,%s,%s,%s,%s)
               RETURNING id,user_id,name,phone,commission_bps,wallet_currency,is_active""",
            (user["id"],body.name,body.phone,body.commission_bps,body.wallet_currency),
        ).fetchone()
        audit(conn, actor["username"], "reseller_create", "reseller", reseller["id"])
        return {**reseller, "username": user["username"], "balance": 0}

@api.patch("/resellers/{reseller_id}/active", dependencies=[Depends(require_roles("admin","manager"))])
def set_reseller_active(reseller_id: int, is_active: bool, actor=Depends(require_roles("admin","manager"))):
    with db() as conn:
        row = conn.execute(
            """UPDATE crm_resellers SET is_active=%s WHERE id=%s
               RETURNING id,user_id,name,is_active""",
            (is_active,reseller_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Reseller not found")
        conn.execute("UPDATE crm_users SET is_active=%s WHERE id=%s", (is_active,row["user_id"]))
        audit(conn, actor["username"], "reseller_status", "reseller", reseller_id)
        return row

@api.post("/resellers/{reseller_id}/credit", status_code=201, dependencies=[Depends(require_roles("admin","manager"))])
def credit_reseller(reseller_id: int, body: CreditInput, actor=Depends(require_roles("admin","manager"))):
    def replay(existing):
        if (existing["reseller_id"], existing["delta"], existing["entry_type"], existing["description"]) != (
            reseller_id, body.amount, "credit", body.description
        ):
            raise HTTPException(409, "Idempotency key conflict")
        return existing

    with db() as conn:
        old = conn.execute(
            "SELECT * FROM crm_reseller_ledger WHERE idempotency_key=%s",
            (body.idempotency_key,),
        ).fetchone()
        if old:
            return replay(old)
        if not conn.execute(
            "SELECT id FROM crm_resellers WHERE id=%s AND is_active=true",
            (reseller_id,),
        ).fetchone():
            raise HTTPException(404, "Active reseller not found")
        row = conn.execute(
            """INSERT INTO crm_reseller_ledger(reseller_id,delta,entry_type,description,idempotency_key,created_by)
               VALUES (%s,%s,'credit',%s,%s,%s)
               ON CONFLICT (idempotency_key) DO NOTHING
               RETURNING *""",
            (reseller_id,body.amount,body.description,body.idempotency_key,actor["username"]),
        ).fetchone()
        if not row:
            # Another request may have committed the same key after our first lookup.
            old = conn.execute(
                "SELECT * FROM crm_reseller_ledger WHERE idempotency_key=%s",
                (body.idempotency_key,),
            ).fetchone()
            if old:
                return replay(old)
            raise HTTPException(409, "Idempotency key conflict")
        audit(conn, actor["username"], "reseller_credit", "reseller", reseller_id)
        return row

@api.get("/resellers/me", dependencies=[Depends(require_roles("reseller"))])
def reseller_me(actor=Depends(require_roles("reseller"))):
    reseller = _reseller_for_actor(actor)
    with db() as conn:
        balance = conn.execute(
            "SELECT COALESCE(sum(delta),0) AS balance FROM crm_reseller_ledger WHERE reseller_id=%s",
            (reseller["id"],),
        ).fetchone()["balance"]
        return {**reseller, "balance": balance}

@api.get("/resellers/{reseller_id}/ledger", dependencies=[Depends(require_roles("admin","manager","reseller"))])
def reseller_ledger(reseller_id: int, actor=Depends(require_roles("admin","manager","reseller"))):
    if actor["role"] == "reseller" and _reseller_for_actor(actor)["id"] != reseller_id:
        raise HTTPException(403, "Cannot access another reseller ledger")
    with db() as conn:
        return conn.execute(
            """SELECT l.id,l.delta,l.entry_type,l.description,l.sale_id,l.created_by,l.created_at,r.wallet_currency AS currency
               FROM crm_reseller_ledger l JOIN crm_resellers r ON r.id=l.reseller_id
               WHERE l.reseller_id=%s ORDER BY l.id DESC LIMIT 500""",
            (reseller_id,),
        ).fetchall()

def _refund_reseller_wallet(sale_id: int, actor_name: str, attempt: int):
    with db() as conn:
        sale = conn.execute(
            """SELECT reseller_id,wallet_charged,provision_attempts
               FROM crm_sales WHERE id=%s FOR UPDATE""",
            (sale_id,),
        ).fetchone()
        if (not sale or not sale["reseller_id"] or not sale["wallet_charged"]
                or sale["provision_attempts"] != attempt):
            return
        for kind, entry_type, description in (
            ("debit", "adjustment", "Refund after failed provisioning"),
            ("commission", "commission", "Reverse commission after failed provisioning"),
        ):
            suffix = f"{sale_id}-{attempt}"
            conn.execute(
                """INSERT INTO crm_reseller_ledger(reseller_id,delta,entry_type,description,sale_id,idempotency_key,created_by)
                   SELECT reseller_id,-delta,%s,%s,sale_id,%s,%s
                   FROM crm_reseller_ledger
                   WHERE reseller_id=%s AND sale_id=%s AND idempotency_key=%s
                   ON CONFLICT (idempotency_key) DO NOTHING""",
                (entry_type,description,f"sale-refund-{kind}-{suffix}",actor_name,
                 sale["reseller_id"],sale_id,f"sale-{kind}-{suffix}"),
            )
        conn.execute("UPDATE crm_sales SET wallet_charged=false WHERE id=%s", (sale_id,))

def _provision_sale(sale_id: int, actor_name: str):
    with db() as conn:
        sale = conn.execute(
            """SELECT s.*,r.is_active AS reseller_active,r.commission_bps,r.wallet_currency
               FROM crm_sales s
               LEFT JOIN crm_resellers r ON r.id=s.reseller_id
               WHERE s.id=%s FOR UPDATE OF s""",
            (sale_id,),
        ).fetchone()
        if not sale:
            raise HTTPException(404, "Sale not found")
        if sale["status"] == "cancelled":
            raise HTTPException(409, "Cancelled sales cannot be provisioned")
        if sale["status"] in ("active", "provisioning"):
            return _sale_view(conn, sale_id)
        attempt = sale["provision_attempts"] + 1
        if sale["paid"] < sale["amount"]:
            conn.execute("UPDATE crm_sales SET status='pending_payment' WHERE id=%s", (sale_id,))
            return _sale_view(conn, sale_id)
        if sale["reseller_id"] and sale["wallet_currency"] != sale["currency"]:
            raise HTTPException(409, "Plan currency does not match the reseller wallet currency")
        if sale["reseller_id"] and not sale["wallet_charged"]:
            if not sale["reseller_active"]:
                raise HTTPException(409, "Reseller account is inactive")
            conn.execute("SELECT id FROM crm_resellers WHERE id=%s FOR UPDATE", (sale["reseller_id"],))
            balance = conn.execute(
                "SELECT COALESCE(sum(delta),0) AS balance FROM crm_reseller_ledger WHERE reseller_id=%s",
                (sale["reseller_id"],),
            ).fetchone()["balance"]
            if balance < sale["amount"]:
                conn.execute("UPDATE crm_sales SET status='pending_credit',last_error='Reseller credit is insufficient' WHERE id=%s", (sale_id,))
                return _sale_view(conn, sale_id)
            if sale["amount"] > 0:
                conn.execute(
                    """INSERT INTO crm_reseller_ledger(reseller_id,delta,entry_type,description,sale_id,idempotency_key,created_by)
                       VALUES (%s,%s,'sale_debit',%s,%s,%s,%s)""",
                    (sale["reseller_id"],-sale["amount"],"Sale "+str(sale_id),sale_id,"sale-debit-"+str(sale_id)+"-"+str(attempt),actor_name),
                )
                commission = sale["amount"] * sale["commission_bps"] // 10000
                if commission:
                    conn.execute(
                        """INSERT INTO crm_reseller_ledger(reseller_id,delta,entry_type,description,sale_id,idempotency_key,created_by)
                           VALUES (%s,%s,'commission',%s,%s,%s,%s)""",
                        (sale["reseller_id"],commission,"Commission for sale "+str(sale_id),sale_id,"sale-commission-"+str(sale_id)+"-"+str(attempt),actor_name),
                    )
        conn.execute("UPDATE crm_sales SET status='provisioning',provision_attempts=%s,wallet_charged=CASE WHEN reseller_id IS NULL THEN wallet_charged ELSE true END,last_error='' WHERE id=%s", (attempt,sale_id))
    try:
        router = get_inventory_row(sale["router_id"])
        with router_client(router) as client:
            settings = client.settings()
            if isinstance(settings,list) and settings:
                settings = settings[0]
            if not isinstance(settings,dict) or not _yes(settings.get("enabled")):
                raise HTTPException(409, "User Manager is disabled on the router")
            if not _yes(settings.get("use-profiles")):
                raise HTTPException(409, "User Manager profile mode is disabled on the router")
            users = client.users()
            if not any(isinstance(u,dict) and u.get("name")==sale["router_username"] for u in users):
                raise HTTPException(404, "User Manager username does not exist on the selected router")
            profiles = client.profiles()
            if not any(isinstance(p,dict) and p.get("name")==sale["profile_name"] for p in profiles):
                raise HTTPException(409, "Plan profile no longer exists on the selected router")
            created = client.assign_profile(sale["router_username"], sale["profile_name"])
            assignment = created[0] if isinstance(created,list) and created else created if isinstance(created,dict) else {}
            assignment_id = str(assignment.get(".id",""))
            end_time = str(assignment.get("end-time",""))
            if not assignment_id or not end_time:
                current = client.user_profiles(sale["router_username"])
                matching = [x for x in current if isinstance(x,dict) and x.get("user")==sale["router_username"] and x.get("profile")==sale["profile_name"]]
                if matching:
                    latest = matching[-1]
                    assignment_id = assignment_id or str(latest.get(".id",""))
                    end_time = end_time or str(latest.get("end-time",""))
        with db() as conn:
            conn.execute(
                """INSERT INTO crm_subscriptions(sale_id,router_id,router_username,profile_name,assignment_id,state,router_end_time)
                   VALUES (%s,%s,%s,%s,%s,'running',%s)
                   ON CONFLICT (sale_id) DO UPDATE SET assignment_id=EXCLUDED.assignment_id,state='running',router_end_time=EXCLUDED.router_end_time,last_synced_at=now()""",
                (sale_id,sale["router_id"],sale["router_username"],sale["profile_name"],assignment_id,end_time),
            )
            conn.execute("UPDATE crm_sales SET status='active',last_error='' WHERE id=%s", (sale_id,))
            audit(conn, actor_name, "sale_provisioned", "sale", sale_id)
            return _sale_view(conn, sale_id)
    except HTTPException as exc:
        _refund_reseller_wallet(sale_id, actor_name, attempt)
        with db() as conn:
            conn.execute("UPDATE crm_sales SET status='provisioning_failed',last_error=%s WHERE id=%s", (str(exc.detail)[:500],sale_id))
            return _sale_view(conn, sale_id)
    except Exception:
        _refund_reseller_wallet(sale_id, actor_name, attempt)
        with db() as conn:
            conn.execute("UPDATE crm_sales SET status='provisioning_failed',last_error='Router provisioning failed' WHERE id=%s", (sale_id,))
            return _sale_view(conn, sale_id)

@api.post("/sales", status_code=201, dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def create_sale(body: SaleCreate, actor=Depends(require_roles("admin","manager","sales","reseller"))):
    reseller_id = body.reseller_id
    if actor["role"] == "reseller":
        own = _reseller_for_actor(actor)
        if reseller_id not in (None, own["id"]):
            raise HTTPException(403, "Cannot create a sale for another reseller")
        reseller_id = own["id"]
    if body.paid > 10**14:
        raise HTTPException(422, "Invalid payment amount")
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)", (body.idempotency_key,))
        old = conn.execute("SELECT * FROM crm_sales WHERE idempotency_key=%s", (body.idempotency_key,)).fetchone()
        if old:
            if (old["customer_id"],old["plan_id"],old["router_username"],old["reseller_id"],old["initial_paid"]) != (body.customer_id,body.plan_id,body.router_username,reseller_id,body.paid):
                raise HTTPException(409, "Idempotency key conflict")
            return _sale_view(conn, old["id"])
        customer = conn.execute("SELECT id,reseller_id FROM crm_customers WHERE id=%s", (body.customer_id,)).fetchone()
        plan = conn.execute("SELECT * FROM crm_plans WHERE id=%s AND is_active=true", (body.plan_id,)).fetchone()
        if not customer or not plan:
            raise HTTPException(404, "Customer or active plan not found")
        if reseller_id is None and customer["reseller_id"] is not None and actor["role"] != "reseller":
            reseller_id = customer["reseller_id"]
        if actor["role"] == "reseller" and customer["reseller_id"] != reseller_id:
            raise HTTPException(403, "Resellers can only sell to customers in their own portfolio")
        if not plan["router_id"]:
            raise HTTPException(409, "Plan is not linked to a User Manager router")
        if body.paid > plan["price"]:
            raise HTTPException(422, "Payment exceeds plan price")
        if reseller_id:
            reseller = conn.execute("SELECT id,wallet_currency FROM crm_resellers WHERE id=%s AND is_active=true", (reseller_id,)).fetchone()
            if not reseller:
                raise HTTPException(404, "Active reseller not found")
            if reseller["wallet_currency"] != plan["currency"]:
                raise HTTPException(409, "Plan currency does not match the reseller wallet currency")
            if customer["reseller_id"] not in (None,reseller_id):
                raise HTTPException(409, "Customer already belongs to another reseller")
            if customer["reseller_id"] is None and actor["role"] != "reseller":
                conn.execute("UPDATE crm_customers SET reseller_id=%s WHERE id=%s", (reseller_id,body.customer_id))
        sale = conn.execute(
            """INSERT INTO crm_sales(customer_id,plan_id,amount,paid,initial_paid,idempotency_key,status,reseller_id,router_id,router_username,profile_name,plan_name,duration_days,currency)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (body.customer_id,body.plan_id,plan["price"],body.paid,body.paid,body.idempotency_key,
             "pending_payment" if body.paid < plan["price"] else "pending_provisioning",
             reseller_id,plan["router_id"],body.router_username,plan["profile"],plan["name"],plan["duration_days"],plan["currency"]),
        ).fetchone()
        if body.paid:
            conn.execute(
                """INSERT INTO crm_payments(sale_id,amount,method,reference,idempotency_key,received_by)
                   VALUES (%s,%s,'manual','Initial payment',%s,%s)""",
                (sale["id"],body.paid,"initial-"+body.idempotency_key,actor["username"]),
            )
        audit(conn, actor["username"], "sale_create", "sale", sale["id"])
        sale_id = sale["id"]
    if body.paid >= plan["price"]:
        return _provision_sale(sale_id, actor["username"])
    with db() as conn:
        return _sale_view(conn, sale_id)

@api.get("/sales", dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def list_sales(actor=Depends(require_roles("admin","manager","sales","reseller"))):
    with db() as conn:
        if actor["role"] == "reseller":
            reseller = _reseller_for_actor(actor)
            return conn.execute(
                """SELECT s.id,s.customer_id,s.plan_id,s.amount,s.paid,s.status,s.last_error,s.created_at,
                          s.router_username,COALESCE(s.plan_name,p.name) AS plan_name,s.currency
                   FROM crm_sales s JOIN crm_plans p ON p.id=s.plan_id
                   WHERE s.reseller_id=%s ORDER BY s.id DESC LIMIT 500""",
                (reseller["id"],),
            ).fetchall()
        return conn.execute(
            """SELECT s.id,s.customer_id,s.plan_id,s.amount,s.paid,s.status,s.last_error,s.created_at,
                      s.router_username,COALESCE(s.plan_name,p.name) AS plan_name,s.currency,r.name AS reseller_name
               FROM crm_sales s JOIN crm_plans p ON p.id=s.plan_id
               LEFT JOIN crm_resellers r ON r.id=s.reseller_id
               ORDER BY s.id DESC LIMIT 500"""
        ).fetchall()

@api.post("/sales/{sale_id}/payments", status_code=201, dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def add_payment(sale_id: int, body: PaymentCreate, actor=Depends(require_roles("admin","manager","sales","reseller"))):
    with db() as conn:
        sale = conn.execute("SELECT * FROM crm_sales WHERE id=%s FOR UPDATE", (sale_id,)).fetchone()
        if not sale:
            raise HTTPException(404, "Sale not found")
        if actor["role"] == "reseller" and sale["reseller_id"] != _reseller_for_actor(actor)["id"]:
            raise HTTPException(403, "Cannot record payment for another reseller's sale")

        def replay(existing):
            if (existing["sale_id"], existing["amount"], existing["method"], existing["reference"]) != (
                sale_id, body.amount, body.method, body.reference
            ):
                raise HTTPException(409, "Payment idempotency conflict")
            return _sale_view(conn, sale_id)

        old = conn.execute("SELECT * FROM crm_payments WHERE idempotency_key=%s", (body.idempotency_key,)).fetchone()
        if old:
            return replay(old)
        if sale["status"] == "cancelled":
            raise HTTPException(409, "Cannot record payment for a cancelled sale")
        if body.idempotency_key.startswith("initial-"):
            raise HTTPException(422, "Payment idempotency key is reserved")
        if sale["paid"] + body.amount > sale["amount"]:
            raise HTTPException(422, "Payment exceeds outstanding balance")
        payment = conn.execute(
            """INSERT INTO crm_payments(sale_id,amount,method,reference,idempotency_key,received_by)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
            (sale_id,body.amount,body.method,body.reference,body.idempotency_key,actor["username"]),
        ).fetchone()
        if not payment:
            # A different sale can race us on the unique key even though this sale is locked.
            old = conn.execute("SELECT * FROM crm_payments WHERE idempotency_key=%s", (body.idempotency_key,)).fetchone()
            if old:
                return replay(old)
            raise HTTPException(409, "Payment idempotency conflict")
        conn.execute("UPDATE crm_sales SET paid=paid+%s,status=CASE WHEN paid+%s>=amount THEN 'pending_provisioning' ELSE 'pending_payment' END WHERE id=%s",
                     (body.amount,body.amount,sale_id))
        audit(conn, actor["username"], "payment_recorded", "sale", sale_id)
        fully_paid = sale["paid"] + body.amount >= sale["amount"]
    if fully_paid:
        return _provision_sale(sale_id, actor["username"])
    with db() as conn:
        return _sale_view(conn, sale_id)

@api.post("/sales/{sale_id}/provision", dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def retry_provision(sale_id: int, actor=Depends(require_roles("admin","manager","sales","reseller"))):
    if actor["role"] == "reseller":
        reseller = _reseller_for_actor(actor)
        with db() as conn:
            sale = conn.execute("SELECT reseller_id FROM crm_sales WHERE id=%s", (sale_id,)).fetchone()
        if not sale or sale["reseller_id"] != reseller["id"]:
            raise HTTPException(403, "Cannot provision another reseller's sale")
    return _provision_sale(sale_id, actor["username"])

@api.get("/subscriptions", dependencies=[Depends(require_roles("admin","manager","sales","support","reseller"))])
def list_subscriptions(actor=Depends(require_roles("admin","manager","sales","support","reseller"))):
    with db() as conn:
        if actor["role"] == "reseller":
            reseller = _reseller_for_actor(actor)
            return conn.execute(
                """SELECT sub.*,s.customer_id,c.name AS customer_name,COALESCE(s.plan_name,p.name) AS plan_name
                   FROM crm_subscriptions sub JOIN crm_sales s ON s.id=sub.sale_id
                   JOIN crm_customers c ON c.id=s.customer_id JOIN crm_plans p ON p.id=s.plan_id
                   WHERE s.reseller_id=%s ORDER BY sub.id DESC LIMIT 500""",
                (reseller["id"],),
            ).fetchall()
        return conn.execute(
            """SELECT sub.*,s.customer_id,c.name AS customer_name,COALESCE(s.plan_name,p.name) AS plan_name
               FROM crm_subscriptions sub JOIN crm_sales s ON s.id=sub.sale_id
               JOIN crm_customers c ON c.id=s.customer_id JOIN crm_plans p ON p.id=s.plan_id
               ORDER BY sub.id DESC LIMIT 500"""
        ).fetchall()

@api.post("/subscriptions/{subscription_id}/sync", dependencies=[Depends(require_roles("admin","manager","sales","support","reseller"))])
def sync_subscription(subscription_id: int, actor=Depends(require_roles("admin","manager","sales","support","reseller"))):
    with db() as conn:
        sub = conn.execute(
            """SELECT sub.*,s.reseller_id FROM crm_subscriptions sub
               JOIN crm_sales s ON s.id=sub.sale_id WHERE sub.id=%s""",
            (subscription_id,),
        ).fetchone()
    if not sub:
        raise HTTPException(404, "Subscription not found")
    if sub["state"] == "cancelled":
        return sub
    if actor["role"] == "reseller" and sub["reseller_id"] != _reseller_for_actor(actor)["id"]:
        raise HTTPException(403, "Cannot sync another reseller's subscription")
    try:
        router = get_inventory_row(sub["router_id"])
        with router_client(router) as client:
            records = client.user_profiles(sub["router_username"])
        match = next((x for x in records if isinstance(x,dict) and sub["assignment_id"] and
                      x.get(".id")==sub["assignment_id"]), None)
        if not match:
            candidates = [x for x in records if isinstance(x,dict) and
                          x.get("user")==sub["router_username"] and x.get("profile")==sub["profile_name"]]
            match = candidates[-1] if candidates else None
        if not match:
            state = "missing"
            end_time = ""
        else:
            state = str(match.get("state","running"))
            end_time = str(match.get("end-time",""))
    except Exception:
        raise HTTPException(502, "Could not synchronize subscription with User Manager") from None
    with db() as conn:
        conn.execute(
            "UPDATE crm_subscriptions SET state=%s,router_end_time=%s,last_synced_at=now() WHERE id=%s",
            (state,end_time,subscription_id),
        )
        audit(conn, actor["username"], "subscription_synced", "subscription", subscription_id)
        return conn.execute("SELECT * FROM crm_subscriptions WHERE id=%s", (subscription_id,)).fetchone()

@api.post("/subscriptions/{subscription_id}/renew", status_code=201, dependencies=[Depends(require_roles("admin","manager","sales","reseller"))])
def renew_subscription(subscription_id: int, body: RenewalCreate, actor=Depends(require_roles("admin","manager","sales","reseller"))):
    with db() as conn:
        row = conn.execute(
            """SELECT s.customer_id,s.plan_id,s.router_username,s.reseller_id
               FROM crm_subscriptions sub JOIN crm_sales s ON s.id=sub.sale_id
               WHERE sub.id=%s""",
            (subscription_id,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Subscription not found")
    return create_sale(SaleCreate(customer_id=row["customer_id"],plan_id=row["plan_id"],
        router_username=row["router_username"],paid=body.paid,reseller_id=row["reseller_id"],
        idempotency_key=body.idempotency_key), actor)

@api.post("/subscriptions/{subscription_id}/cancel", dependencies=[Depends(require_roles("admin","manager"))])
def cancel_subscription(subscription_id: int, actor=Depends(require_roles("admin","manager"))):
    with db() as conn:
        sub = conn.execute("SELECT * FROM crm_subscriptions WHERE id=%s FOR UPDATE", (subscription_id,)).fetchone()
    if not sub:
        raise HTTPException(404, "Subscription not found")
    if sub["state"] == "cancelled":
        return {"cancelled": True}
    if sub["assignment_id"]:
        try:
            router = get_inventory_row(sub["router_id"])
            with router_client(router) as client:
                client.delete_user_profile(sub["assignment_id"])
        except Exception:
            raise HTTPException(502, "Could not remove the User Manager profile assignment") from None
    with db() as conn:
        conn.execute("UPDATE crm_subscriptions SET state='cancelled',last_synced_at=now() WHERE id=%s", (subscription_id,))
        conn.execute("UPDATE crm_sales SET status='cancelled' WHERE id=%s", (sub["sale_id"],))
        audit(conn, actor["username"], "subscription_cancelled", "subscription", subscription_id)
    return {"cancelled": True}

@api.get("/payments", dependencies=[Depends(require_roles("admin","manager","sales"))])
def list_payments():
    with db() as conn:
        return conn.execute(
            """SELECT p.*,s.customer_id,c.name AS customer_name,s.plan_id
               FROM crm_payments p JOIN crm_sales s ON s.id=p.sale_id
               JOIN crm_customers c ON c.id=s.customer_id ORDER BY p.id DESC LIMIT 1000"""
        ).fetchall()

@api.get("/accounting/summary", dependencies=[Depends(require_roles("admin","manager"))])
def accounting_summary(start_date: date | None = None, end_date: date | None = None):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "Start date must not be after end date")
    with db() as conn:
        sales = conn.execute(
            """SELECT s.currency,count(*) AS sale_count,COALESCE(sum(s.amount),0) AS invoiced,
                      COALESCE(sum(s.paid),0) AS received,COALESCE(sum(s.amount-s.paid),0) AS receivable
               FROM crm_sales s JOIN crm_plans p ON p.id=s.plan_id
               WHERE s.status <> 'cancelled'
                 AND (%s::date IS NULL OR s.created_at::date >= %s::date)
                 AND (%s::date IS NULL OR s.created_at::date <= %s::date)
               GROUP BY s.currency ORDER BY s.currency""",
            (start_date,start_date,end_date,end_date),
        ).fetchall()
        payments = conn.execute(
            """SELECT s.currency,count(*) AS payment_count,COALESCE(sum(pm.amount),0) AS total
               FROM crm_payments pm JOIN crm_sales s ON s.id=pm.sale_id
               JOIN crm_plans pl ON pl.id=s.plan_id
               WHERE (%s::date IS NULL OR pm.created_at::date >= %s::date)
                 AND (%s::date IS NULL OR pm.created_at::date <= %s::date)
               GROUP BY s.currency ORDER BY s.currency""",
            (start_date,start_date,end_date,end_date),
        ).fetchall()
        resellers = conn.execute("SELECT count(*) AS reseller_count FROM crm_resellers").fetchone()
        wallet_balances = conn.execute(
            """SELECT r.wallet_currency AS currency,COALESCE(sum(l.delta),0) AS balance
               FROM crm_resellers r LEFT JOIN crm_reseller_ledger l ON l.reseller_id=r.id
               GROUP BY r.wallet_currency ORDER BY r.wallet_currency"""
        ).fetchall()
        commissions = conn.execute(
            """SELECT r.wallet_currency AS currency,COALESCE(sum(l.delta),0) AS total
               FROM crm_reseller_ledger l JOIN crm_resellers r ON r.id=l.reseller_id
               WHERE l.entry_type='commission'
                 AND (%s::date IS NULL OR l.created_at::date >= %s::date)
                 AND (%s::date IS NULL OR l.created_at::date <= %s::date)
               GROUP BY r.wallet_currency ORDER BY r.wallet_currency""",
            (start_date,start_date,end_date,end_date),
        ).fetchall()
        return {"period":{"start_date":start_date,"end_date":end_date},
                "sales":sales,"payments":payments,"resellers":resellers,
                "reseller_wallet_balances":wallet_balances,
                "reseller_commissions":commissions}

@api.get("/accounting/ledger", dependencies=[Depends(require_roles("admin","manager"))])
def accounting_ledger(start_date: date | None = None, end_date: date | None = None):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "Start date must not be after end date")
    with db() as conn:
        return conn.execute(
            """SELECT 'payment' AS kind,pm.id,pm.amount AS delta,pm.method AS detail,
                      pm.reference,pm.received_by AS actor,pm.created_at,pm.sale_id,s.currency
               FROM crm_payments pm JOIN crm_sales s ON s.id=pm.sale_id
               JOIN crm_plans pl ON pl.id=s.plan_id
               WHERE (%s::date IS NULL OR pm.created_at::date >= %s::date)
                 AND (%s::date IS NULL OR pm.created_at::date <= %s::date)
               UNION ALL
               SELECT 'reseller_'||l.entry_type AS kind,l.id,l.delta,l.description AS detail,
                      '' AS reference,l.created_by AS actor,l.created_at,l.sale_id,r.wallet_currency AS currency
               FROM crm_reseller_ledger l JOIN crm_resellers r ON r.id=l.reseller_id
               WHERE (%s::date IS NULL OR l.created_at::date >= %s::date)
                 AND (%s::date IS NULL OR l.created_at::date <= %s::date)
               ORDER BY created_at DESC LIMIT 1000""",
            (start_date,start_date,end_date,end_date,start_date,start_date,end_date,end_date),
        ).fetchall()

@api.get("/reports/sales-by-plan", dependencies=[Depends(require_roles("admin","manager"))])
def sales_by_plan(start_date: date | None = None, end_date: date | None = None):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "Start date must not be after end date")
    with db() as conn:
        return conn.execute(
            """SELECT p.id AS plan_id,COALESCE(s.plan_name,p.name) AS plan_name,COALESCE(s.currency,p.currency) AS currency,
                      count(s.id) AS sales,COALESCE(sum(s.amount),0) AS invoiced,
                      COALESCE(sum(s.paid),0) AS received,
                      COALESCE(sum(s.amount-s.paid),0) AS receivable
               FROM crm_plans p LEFT JOIN crm_sales s ON s.plan_id=p.id
                 AND s.status <> 'cancelled'
                 AND (%s::date IS NULL OR s.created_at::date >= %s::date)
                 AND (%s::date IS NULL OR s.created_at::date <= %s::date)
               GROUP BY p.id,COALESCE(s.plan_name,p.name),COALESCE(s.currency,p.currency) ORDER BY invoiced DESC,plan_name""",
            (start_date,start_date,end_date,end_date),
        ).fetchall()

@api.get("/reports/reseller-performance", dependencies=[Depends(require_roles("admin","manager"))])
def reseller_performance():
    with db() as conn:
        return conn.execute(
            """SELECT r.id,r.name,u.username,r.commission_bps,r.wallet_currency,r.is_active,
                      COALESCE((SELECT sum(s.amount) FROM crm_sales s
                                WHERE s.reseller_id=r.id AND s.status <> 'cancelled'),0) AS sales_amount,
                      (SELECT count(*) FROM crm_sales s
                       WHERE s.reseller_id=r.id AND s.status <> 'cancelled') AS sales_count,
                      COALESCE((SELECT sum(l.delta) FROM crm_reseller_ledger l
                                WHERE l.reseller_id=r.id AND l.entry_type='commission'),0) AS commission_total,
                      COALESCE((SELECT sum(l.delta) FROM crm_reseller_ledger l
                                WHERE l.reseller_id=r.id),0) AS wallet_balance
               FROM crm_resellers r JOIN crm_users u ON u.id=r.user_id
               ORDER BY sales_amount DESC,r.name"""
        ).fetchall()

@api.get("/audit", dependencies=[Depends(require_roles("admin"))])
def audit_events(limit: int = Query(default=100, ge=1, le=500)):
    """Return a bounded, read-only view of security, router and business audit events."""
    with db() as conn:
        return conn.execute(
            """SELECT * FROM (
                   SELECT 'security'::text AS category,id,actor_username AS actor,
                          event_type AS action,subject_username AS entity,success,created_at
                   FROM crm_security_audit
                   UNION ALL
                   SELECT 'router'::text AS category,id,actor,action,router_id AS entity,
                          true AS success,created_at
                   FROM crm_router_audit
                   UNION ALL
                   SELECT 'business'::text AS category,id,actor,action,
                          entity_type || ':' || entity_id AS entity,true AS success,created_at
                   FROM crm_business_audit
               ) AS events
               ORDER BY created_at DESC,id DESC
               LIMIT %s""",
            (limit,),
        ).fetchall()

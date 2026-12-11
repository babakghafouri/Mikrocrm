import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from typing import Annotated
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

ROLES = {"admin", "manager", "sales", "support", "reseller"}
router = APIRouter(prefix="/api/auth", tags=["authentication"])

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

def _unb64(value: str) -> bytes:
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if _b64(decoded) != value:
        raise ValueError("Non-canonical base64url")
    return decoded

def _jwt_secret() -> bytes:
    secret = os.environ.get("CRM_JWT_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "Authentication is not configured")
    return secret.encode()

def hash_password(password: str) -> str:
    if len(password) < 14 or len(password) > 256:
        raise ValueError("Password must contain 14 to 256 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + _b64(salt) + "$" + _b64(digest)

def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, salt_text, digest_text = stored.split("$", 2)
        if algorithm != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode(), salt=_unb64(salt_text), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(digest, _unb64(digest_text))
    except (ValueError, TypeError, binascii.Error):
        return False

def issue_token(user_id: int, role: str, username: str, token_version: int = 0) -> str:
    now = int(time.time())
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":"), sort_keys=True).encode())
    payload = _b64(json.dumps({"sub": str(user_id), "role": role, "username": username, "ver": token_version, "iat": now, "exp": now + 8 * 60 * 60}, separators=(",", ":"), sort_keys=True).encode())
    signing_input = header + "." + payload
    signature = _b64(hmac.new(_jwt_secret(), signing_input.encode(), hashlib.sha256).digest())
    return signing_input + "." + signature

def decode_token(token: str):
    try:
        header_text, body, signature = token.split(".")
        header = json.loads(_unb64(header_text))
        if header != {"alg": "HS256", "typ": "JWT"}:
            return None
        signing_input = header_text + "." + body
        expected = hmac.new(_jwt_secret(), signing_input.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature)):
            return None
        payload = json.loads(_unb64(body))
        if int(payload["exp"]) <= int(time.time()) or int(payload["sub"]) <= 0 or int(payload.get("ver",0)) < 0 or payload["role"] not in ROLES:
            return None
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError, HTTPException, binascii.Error):
        return None

class Login(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=1, max_length=256)

class NewUser(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=14, max_length=256)
    role: str = Field(pattern=r"^(admin|manager|sales|support|reseller)$")

class ActiveChange(BaseModel):
    is_active: bool

class RoleChange(BaseModel):
    role: str = Field(pattern=r"^(admin|manager|sales|support|reseller)$")

class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=14, max_length=256)

def _db():
    from app.core import db
    return db()

def initialize_security_audit():
    with _db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS crm_security_audit (
                id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                actor_user_id bigint REFERENCES crm_users(id) ON DELETE SET NULL,
                actor_username text NOT NULL,
                event_type text NOT NULL,
                subject_user_id bigint REFERENCES crm_users(id) ON DELETE SET NULL,
                subject_username text NOT NULL DEFAULT '',
                success boolean NOT NULL DEFAULT true,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS crm_security_audit_created_at_idx ON crm_security_audit(created_at DESC)"
        )

def security_audit(conn, actor_username, event_type, *, actor_user_id=None,
                   subject_username="", subject_user_id=None, success=True):
    conn.execute(
        """INSERT INTO crm_security_audit(
               actor_user_id,actor_username,event_type,subject_user_id,subject_username,success
           ) VALUES (%s,%s,%s,%s,%s,%s)""",
        (actor_user_id,actor_username,event_type,subject_user_id,subject_username,success),
    )

def bootstrap_admin():
    username = os.environ.get("CRM_BOOTSTRAP_ADMIN_USERNAME", "").strip().lower()
    password = os.environ.get("CRM_BOOTSTRAP_ADMIN_PASSWORD", "")
    if not username and not password:
        return
    if not re.fullmatch(r"[a-zA-Z0-9_.@-]{3,64}", username) or len(password) < 14:
        raise RuntimeError("Bootstrap admin credentials are invalid; use a 14+ character password")
    encoded = hash_password(password)
    with _db() as conn:
        count = conn.execute("SELECT count(*) AS n FROM crm_users WHERE role='admin'").fetchone()["n"]
        if count == 0:
            inserted = conn.execute("INSERT INTO crm_users(username,password_hash,role) VALUES (%s,%s,'admin') ON CONFLICT (username) DO NOTHING RETURNING id", (username, encoded)).fetchone()
            if not inserted:
                raise RuntimeError("Bootstrap username already exists; choose a different username")
            security_audit(conn, "system", "bootstrap_admin_created",
                           subject_username=username, subject_user_id=inserted["id"])

@router.post("/login")
def login(body: Login):
    username = body.username.strip().lower()
    with _db() as conn:
        user = conn.execute("SELECT id,username,password_hash,role,is_active,token_version FROM crm_users WHERE username=%s", (username,)).fetchone()
        valid = bool(user and user["is_active"] and verify_password(body.password, user["password_hash"]))
        security_audit(
            conn, username, "login_succeeded" if valid else "login_failed",
            actor_user_id=user["id"] if valid else None,
            subject_username=username, subject_user_id=user["id"] if user else None,
            success=valid,
        )
    if not valid:
        raise HTTPException(401, "Invalid username or password")
    return {"access_token": issue_token(user["id"], user["role"], user["username"], user["token_version"]), "token_type": "bearer", "expires_in": 28800}

def current_user(authorization: Annotated[str | None, Header()] = None):
    token = (authorization or "").removeprefix("Bearer ").strip()
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(401, "Unauthorized")
    with _db() as conn:
        user = conn.execute("SELECT id,username,role,is_active,token_version FROM crm_users WHERE id=%s", (int(payload["sub"]),)).fetchone()
    if not user or not user["is_active"] or payload.get("ver",0) != user["token_version"]:
        raise HTTPException(401, "Unauthorized")
    return user

def require_admin(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Administrator role required")
    return user

@router.get("/me")
def me(user=Depends(current_user)):
    return {"id": user["id"], "username": user["username"], "role": user["role"]}

@router.post("/change-password")
def change_password(body: PasswordChange, user=Depends(current_user)):
    with _db() as conn:
        row = conn.execute("SELECT password_hash FROM crm_users WHERE id=%s", (user["id"],)).fetchone()
        valid = bool(row and verify_password(body.current_password, row["password_hash"]))
        if not valid:
            security_audit(
                conn, user["username"], "password_change_failed",
                actor_user_id=user["id"], subject_username=user["username"],
                subject_user_id=user["id"], success=False,
            )
        else:
            updated = conn.execute(
                "UPDATE crm_users SET password_hash=%s,token_version=token_version+1 WHERE id=%s RETURNING id,token_version",
                (hash_password(body.new_password), user["id"]),
            ).fetchone()
            if updated:
                security_audit(
                    conn, user["username"], "password_changed",
                    actor_user_id=user["id"], subject_username=user["username"],
                    subject_user_id=user["id"],
                )
    if not valid:
        raise HTTPException(401, "Current password is incorrect")
    if not updated:
        raise HTTPException(404, "User not found")
    return {"changed": True}

@router.get("/users")
def users(_admin=Depends(require_admin)):
    with _db() as conn:
        return conn.execute("SELECT id,username,role,is_active,created_at FROM crm_users ORDER BY id").fetchall()

@router.post("/users", status_code=201)
def create_user(body: NewUser, admin=Depends(require_admin)):
    username = body.username.strip().lower()
    password_hash = hash_password(body.password)
    with _db() as conn:
        try:
            created = conn.execute(
                "INSERT INTO crm_users(username,password_hash,role) VALUES (%s,%s,%s) RETURNING id,username,role,is_active,created_at",
                (username,password_hash,body.role),
            ).fetchone()
        except Exception as exc:
            if getattr(exc, "sqlstate", None) == "23505":
                raise HTTPException(409, "Username already exists") from None
            raise
        security_audit(
            conn, admin["username"], "user_created",
            actor_user_id=admin["id"], subject_username=created["username"],
            subject_user_id=created["id"],
        )
        return created

@router.patch("/users/{user_id}/active")
def set_user_active(user_id: int, body: ActiveChange, admin=Depends(require_admin)):
    if user_id == admin["id"] and not body.is_active:
        raise HTTPException(409, "You cannot deactivate your own account")
    with _db() as conn:
        user = conn.execute("UPDATE crm_users SET is_active=%s,token_version=token_version+1 WHERE id=%s RETURNING id,username,role,is_active", (body.is_active,user_id)).fetchone()
        if user:
            security_audit(
                conn, admin["username"], "user_activated" if body.is_active else "user_deactivated",
                actor_user_id=admin["id"], subject_username=user["username"],
                subject_user_id=user["id"],
            )
    if not user:
        raise HTTPException(404, "User not found")
    return user

@router.patch("/users/{user_id}/role")
def set_user_role(user_id: int, body: RoleChange, admin=Depends(require_admin)):
    if user_id == admin["id"] and body.role != "admin":
        raise HTTPException(409, "You cannot remove your own administrator role")
    with _db() as conn:
        user = conn.execute("UPDATE crm_users SET role=%s,token_version=token_version+1 WHERE id=%s RETURNING id,username,role,is_active", (body.role,user_id)).fetchone()
        if user:
            security_audit(
                conn, admin["username"], "user_role_changed",
                actor_user_id=admin["id"], subject_username=user["username"],
                subject_user_id=user["id"],
            )
    if not user:
        raise HTTPException(404, "User not found")
    return user

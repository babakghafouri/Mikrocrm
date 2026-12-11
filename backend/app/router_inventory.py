"""Web-managed RouterOS inventory and controlled User Manager operations."""
import ipaddress
import os
import ssl
import socket
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field, SecretStr

from app.core import db, require_roles
from app.router_api import projected, singleton
from app.routeros import RouterOS, record_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_router_inventory (
 id text PRIMARY KEY, label text NOT NULL, host text NOT NULL,
 port integer NOT NULL, service_role text NOT NULL,
 username text NOT NULL, encrypted_password text NOT NULL,
 ca_pem text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS crm_router_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 router_id text NOT NULL, actor text NOT NULL, action text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
"""
PUBLIC = "id,label,host,port,service_role,username,created_at"

def initialize_inventory():
    with db() as conn:
        conn.execute(SCHEMA)

class SafeRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def safe(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Invalid router configuration") from None
        return safe

admin = require_roles("admin")
api = APIRouter(prefix="/api/crm/router-inventory", dependencies=[Depends(admin)], route_class=SafeRoute)

class RouterInput(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    host: str = Field(min_length=1, max_length=45)
    port: int = Field(default=443, ge=1, le=65535)
    service_role: str = Field(default="both", pattern="^(nas|user-manager|both)$")
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr | None = None
    ca_pem: str = Field(default="", max_length=32768)

def target(host, port):
    try:
        ip = ipaddress.IPv4Address(host)
        networks = [ipaddress.IPv4Network(n.strip(), strict=True) for n in os.getenv("CRM_ROUTER_ALLOWED_CIDRS", "").split(",") if n.strip()]
        ports = {int(p) for p in os.getenv("CRM_ROUTER_ALLOWED_PORTS", "443").split(",")}
        if (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified
            or ip.is_reserved or not any(ip in n for n in networks) or port not in ports
            or any(ip in n and n.prefixlen < 31 and ip in (n.network_address, n.broadcast_address)
                   for n in networks)):
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "Router IP or port is outside the configured allowlist") from None
    return f"https://{ip}:{port}"

def cipher():
    try:
        return Fernet(os.environ["CRM_ROUTER_ENCRYPTION_KEY"].encode("ascii"))
    except (KeyError, ValueError, UnicodeError):
        raise HTTPException(503, "Router encryption key is not configured") from None

def context(ca_pem):
    import certifi
    ctx = ssl.create_default_context(cafile=certifi.where())
    if ca_pem:
        try:
            ctx.load_verify_locations(cadata=ca_pem)
        except (ssl.SSLError, ValueError):
            raise HTTPException(422, "Invalid CA certificate") from None
    return ctx

def audit(conn, router_id, actor, action):
    conn.execute("INSERT INTO crm_router_audit(router_id,actor,action) VALUES (%s,%s,%s)", (router_id,actor,action))

def is_yes(value):
    return str(value).strip().lower() in ("yes","true","1")

def encrypted(body, old=None):
    if body.password is None:
        if old is not None:
            return old
        raise HTTPException(422, "Password is required")
    secret = body.password.get_secret_value()
    if not 1 <= len(secret) <= 512:
        raise HTTPException(422, "Invalid password length")
    return cipher().encrypt(secret.encode()).decode()


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: SecretStr = Field(min_length=8, max_length=512)
    group: str = Field(default="default", min_length=1, max_length=128)
    shared_users: int = Field(default=1, ge=1, le=1000)
    comment: str = Field(default="", max_length=255)

class UserUpdate(BaseModel):
    password: SecretStr | None = Field(default=None, min_length=8, max_length=512)
    disabled: bool | None = None
    shared_users: int | None = Field(default=None, ge=1, le=1000)
    comment: str | None = Field(default=None, max_length=255)
    group: str | None = Field(default=None, min_length=1, max_length=128)

def router_client(row):
    try:
        password = cipher().decrypt(row["encrypted_password"].encode()).decode()
    except InvalidToken:
        raise HTTPException(503, "Router credentials cannot be decrypted") from None
    return RouterOS(target(row["host"], row["port"]), row["username"], password,
                    verify=context(row["ca_pem"]))

def get_inventory_row(router_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM crm_router_inventory WHERE id=%s", (router_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Router not found")
    if row["service_role"] == "nas":
        raise HTTPException(409, "User Manager is not enabled for this router")
    return row

def user_manager_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code in (401, 403):
            raise HTTPException(502, "Router authentication or permissions failed") from None
        if exc.response.status_code == 404:
            raise HTTPException(409, "User Manager endpoint is unavailable") from None
    if isinstance(exc, httpx.TimeoutException):
        raise HTTPException(504, "Router connection timed out") from None
    raise HTTPException(502, "User Manager operation failed") from None

@api.get("/{router_id}/users/{username}/monitor")
def monitor_user(router_id: str, username: str):
    if not username or len(username) > 128 or not all(c.isalnum() or c in "_.@-" for c in username):
        raise HTTPException(422, "Invalid User Manager username")
    data = _call(router_id, lambda client: client.monitor_user(username))
    if isinstance(data,dict):
        data = [data]
    return projected(data, ("name","total-uptime","total-download","total-upload","active-sessions","actual-profile"))

@api.get("/{router_id}/sessions")
def list_sessions(router_id: str):
    row = get_inventory_row(router_id)
    try:
        with router_client(row) as client:
            return projected(client.sessions(), (".id","user","started","ended","active","download","upload","uptime","calling-station-id","nas-ip-address","status"))
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)

@api.get("/{router_id}/users")
def list_users(router_id: str):
    row = get_inventory_row(router_id)
    try:
        with router_client(row) as client:
            return projected(client.users(), (".id", "name", "disabled"))
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)

@api.post("/{router_id}/users", status_code=201)
def create_user(router_id: str, body: UserCreate, actor=Depends(admin)):
    row = get_inventory_row(router_id)
    payload = {"name": body.name, "password": body.password.get_secret_value(),
               "group": body.group, "shared-users": body.shared_users,
               "comment": body.comment}
    try:
        with router_client(row) as client:
            settings = client.settings()
            if isinstance(settings,list) and settings:
                settings = settings[0]
            if not isinstance(settings,dict) or not is_yes(settings.get("enabled")):
                raise HTTPException(409, "User Manager is disabled on the router")
            client.create_user(payload)
        with db() as conn:
            audit(conn, router_id, actor["username"], "user_create")
        return {"created": True, "name": body.name}
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)

@api.patch("/{router_id}/users/{user_id}")
def update_user(router_id: str, user_id: str, body: UserUpdate, actor=Depends(admin)):
    _item_id(user_id)
    payload = body.model_dump(exclude_none=True)
    if "password" in payload:
        payload["password"] = body.password.get_secret_value()
    if not payload:
        raise HTTPException(422, "No user changes supplied")
    if "shared_users" in payload:
        payload["shared-users"] = payload.pop("shared_users")
    if "disabled" in payload:
        payload["disabled"] = "yes" if payload["disabled"] else "no"
    row = get_inventory_row(router_id)
    try:
        with router_client(row) as client:
            client.update_user(user_id, payload)
        with db() as conn:
            audit(conn, router_id, actor["username"], "user_update")
        return {"updated": True}
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)

@api.delete("/{router_id}/users/{user_id}")
def delete_user(router_id: str, user_id: str, actor=Depends(admin)):
    _item_id(user_id)
    row = get_inventory_row(router_id)
    try:
        with router_client(row) as client:
            client.delete_user(user_id)
        with db() as conn:
            audit(conn, router_id, actor["username"], "user_delete")
        return {"deleted": True}
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)


class ProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_. -]+$")
    name_for_users: str = Field(default="", max_length=128)
    comment: str = Field(default="", max_length=255)
    starts_when: str = Field(default="assigned", pattern=r"^(assigned|first-auth)$")
    validity: str = Field(default="unlimited", pattern=r"^(unlimited|(?:[0-9]+[wdhms]){1,5})$")
    override_shared_users: str = Field(default="off", pattern=r"^(off|unlimited|[1-9][0-9]{0,3})$")

class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_. -]+$")
    name_for_users: str | None = Field(default=None, max_length=128)
    comment: str | None = Field(default=None, max_length=255)
    starts_when: str | None = Field(default=None, pattern=r"^(assigned|first-auth)$")
    validity: str | None = Field(default=None, pattern=r"^(unlimited|(?:[0-9]+[wdhms]){1,5})$")
    override_shared_users: str | None = Field(default=None, pattern=r"^(off|unlimited|[1-9][0-9]{0,3})$")

class LimitationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_. -]+$")
    comment: str = Field(default="", max_length=255)
    download_limit: int = Field(default=0, ge=0, le=10**15)
    upload_limit: int = Field(default=0, ge=0, le=10**15)
    transfer_limit: int = Field(default=0, ge=0, le=10**15)
    uptime_limit: str = Field(default="00:00:00", pattern=r"^(?:[0-9]+[wdhms]|[0-9]{1,3}:[0-5][0-9]:[0-5][0-9])$")
    rate_limit_rx: str = Field(default="", max_length=32, pattern=r"^[0-9kKmMgG/]*$")
    rate_limit_tx: str = Field(default="", max_length=32, pattern=r"^[0-9kKmMgG/]*$")
    reset_counters_interval: str = Field(default="disabled", pattern=r"^(hourly|daily|weekly|monthly|disabled)$")

class LimitationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_. -]+$")
    comment: str | None = Field(default=None, max_length=255)
    download_limit: int | None = Field(default=None, ge=0, le=10**15)
    upload_limit: int | None = Field(default=None, ge=0, le=10**15)
    transfer_limit: int | None = Field(default=None, ge=0, le=10**15)
    uptime_limit: str | None = Field(default=None, pattern=r"^(?:[0-9]+[wdhms]|[0-9]{1,3}:[0-5][0-9]:[0-5][0-9])$")
    rate_limit_rx: str | None = Field(default=None, max_length=32, pattern=r"^[0-9kKmMgG/]*$")
    rate_limit_tx: str | None = Field(default=None, max_length=32, pattern=r"^[0-9kKmMgG/]*$")
    reset_counters_interval: str | None = Field(default=None, pattern=r"^(hourly|daily|weekly|monthly|disabled)$")

class ProfileLimitationInput(BaseModel):
    profile: str = Field(min_length=1, max_length=128)
    limitation: str = Field(min_length=1, max_length=128)
    from_time: str = Field(default="00:00:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$")
    till_time: str = Field(default="23:59:59", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]$")
    weekdays: str = Field(default="Sunday,Monday,Tuesday,Wednesday,Thursday,Friday,Saturday", max_length=128)
    comment: str = Field(default="", max_length=255)

class ProfileAssign(BaseModel):
    profile: str = Field(min_length=1, max_length=128)

def _item_id(value):
    try:
        return record_id(value)
    except ValueError:
        raise HTTPException(422, "Invalid RouterOS record ID") from None

def _call(router_id, operation):
    row = get_inventory_row(router_id)
    try:
        with router_client(row) as client:
            return operation(client)
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)

def _profile_action(client, operation):
    settings = singleton(client.settings(), ("enabled", "use-profiles"))
    if not is_yes(settings.get("enabled")):
        raise HTTPException(409, "User Manager is disabled on the router")
    if not is_yes(settings.get("use-profiles")):
        raise HTTPException(409, "Enable User Manager use-profiles before assigning or activating profiles")
    return operation(client)


def _payload(model):
    return {key.replace("_", "-"): value for key, value in model.model_dump(exclude_none=True).items()}

@api.get("/{router_id}/profiles")
def list_profiles(router_id: str):
    return _call(router_id, lambda c: projected(c.profiles(), (".id","name","name-for-users","comment","starts-when","validity","override-shared-users")))

@api.post("/{router_id}/profiles", status_code=201)
def create_profile(router_id: str, body: ProfileCreate, actor=Depends(admin)):
    result = _call(router_id, lambda c: c.create_profile(_payload(body)))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_create")
    return {"created": True, "profile": result if isinstance(result, dict) else {"name": body.name}}

@api.patch("/{router_id}/profiles/{profile_id}")
def update_profile(router_id: str, profile_id: str, body: ProfileUpdate, actor=Depends(admin)):
    _item_id(profile_id)
    payload = _payload(body)
    if not payload:
        raise HTTPException(422, "No profile changes supplied")
    result = _call(router_id, lambda c: c.update_profile(profile_id, payload))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_update")
    return {"updated": True, "profile": result if isinstance(result, dict) else {}}

@api.delete("/{router_id}/profiles/{profile_id}")
def delete_profile(router_id: str, profile_id: str, actor=Depends(admin)):
    _item_id(profile_id)
    _call(router_id, lambda c: c.delete_profile(profile_id))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_delete")
    return {"deleted": True}

@api.get("/{router_id}/limitations")
def list_limitations(router_id: str):
    return _call(router_id, lambda c: projected(c.limitations(), (".id","name","comment","download-limit","upload-limit","transfer-limit","uptime-limit","rate-limit-rx","rate-limit-tx","reset-counters-interval")))

@api.post("/{router_id}/limitations", status_code=201)
def create_limitation(router_id: str, body: LimitationCreate, actor=Depends(admin)):
    result = _call(router_id, lambda c: c.create_limitation(_payload(body)))
    with db() as conn:
        audit(conn, router_id, actor["username"], "limitation_create")
    return {"created": True, "limitation": result if isinstance(result, dict) else {"name": body.name}}

@api.patch("/{router_id}/limitations/{limitation_id}")
def update_limitation(router_id: str, limitation_id: str, body: LimitationUpdate, actor=Depends(admin)):
    _item_id(limitation_id)
    payload = _payload(body)
    if not payload:
        raise HTTPException(422, "No limitation changes supplied")
    result = _call(router_id, lambda c: c.update_limitation(limitation_id, payload))
    with db() as conn:
        audit(conn, router_id, actor["username"], "limitation_update")
    return {"updated": True, "limitation": result if isinstance(result, dict) else {}}

@api.delete("/{router_id}/limitations/{limitation_id}")
def delete_limitation(router_id: str, limitation_id: str, actor=Depends(admin)):
    _item_id(limitation_id)
    _call(router_id, lambda c: c.delete_limitation(limitation_id))
    with db() as conn:
        audit(conn, router_id, actor["username"], "limitation_delete")
    return {"deleted": True}

@api.get("/{router_id}/profile-limitations")
def list_profile_limitations(router_id: str):
    return _call(router_id, lambda c: projected(c.profile_limitations(), (".id","profile","limitation","from-time","till-time","weekdays","comment")))

@api.post("/{router_id}/profile-limitations", status_code=201)
def create_profile_limitation(router_id: str, body: ProfileLimitationInput, actor=Depends(admin)):
    result = _call(router_id, lambda c: c.create_profile_limitation(_payload(body)))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_limitation_create")
    return {"created": True, "link": result if isinstance(result, dict) else {}}

@api.delete("/{router_id}/profile-limitations/{link_id}")
def delete_profile_limitation(router_id: str, link_id: str, actor=Depends(admin)):
    _item_id(link_id)
    _call(router_id, lambda c: c.delete_profile_limitation(link_id))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_limitation_delete")
    return {"deleted": True}

@api.get("/{router_id}/user-profiles")
def list_user_profiles(router_id: str, username: str | None = None):
    return _call(router_id, lambda c: projected(c.user_profiles(username), (".id","user","profile","end-time","state")))

@api.post("/{router_id}/users/{username}/profiles", status_code=201)
def assign_profile(router_id: str, username: str, body: ProfileAssign, actor=Depends(admin)):
    if not username or len(username) > 128:
        raise HTTPException(422, "Invalid username")
    result = _call(router_id, lambda c: _profile_action(c, lambda client: client.assign_profile(username, body.profile)))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_assign")
    return {"assigned": True, "assignment": result if isinstance(result, dict) else {"user": username, "profile": body.profile}}

@api.post("/{router_id}/user-profiles/{assignment_id}/activate")
def activate_profile_assignment(router_id: str, assignment_id: str, actor=Depends(admin)):
    _item_id(assignment_id)
    _call(router_id, lambda c: _profile_action(c, lambda client: client.activate_user_profile(assignment_id)))
    try:
        with db() as conn:
            audit(conn, router_id, actor["username"], "profile_activate")
        return {"activated": True}
    except (httpx.HTTPError, ValueError) as exc:
        user_manager_error(exc)

@api.delete("/{router_id}/user-profiles/{assignment_id}")
def remove_profile_assignment(router_id: str, assignment_id: str, actor=Depends(admin)):
    _item_id(assignment_id)
    _call(router_id, lambda c: c.delete_user_profile(assignment_id))
    with db() as conn:
        audit(conn, router_id, actor["username"], "profile_unassign")
    return {"deleted": True}

class PreflightInput(BaseModel):
    host: str = Field(min_length=1, max_length=45)
    port: int = Field(default=443, ge=1, le=65535)
    ca_pem: str = Field(default="", max_length=32768)

@api.post("/preflight")
def preflight(body: PreflightInput):
    """Check TLS without transmitting credentials or changing the router."""
    target(body.host, body.port)
    ctx = context(body.ca_pem)
    try:
        with socket.create_connection((body.host, body.port), timeout=5) as raw:
            with ctx.wrap_socket(raw, server_hostname=body.host) as tls:
                cert = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
                return {"tls_verified": True, "tls_version": tls.version(),
                        "fingerprint_sha256": cert.fingerprint(hashes.SHA256()).hex(),
                        "expires_at": cert.not_valid_after_utc.isoformat()}
    except ssl.SSLCertVerificationError:
        raise HTTPException(422, "Certificate trust or IP verification failed; provide a trusted CA") from None
    except (TimeoutError, socket.timeout):
        raise HTTPException(504, "Router connection timed out") from None
    except (OSError, ValueError):
        raise HTTPException(502, "HTTPS service unavailable") from None

@api.get("")
def inventory():
    with db() as conn:
        return conn.execute(f"SELECT {PUBLIC} FROM crm_router_inventory ORDER BY label,id").fetchall()

@api.post("", status_code=201)
def add(body: RouterInput, actor=Depends(admin)):
    target(body.host,body.port)
    context(body.ca_pem)
    password = encrypted(body)
    router_id = uuid4().hex
    check({"host":body.host,"port":body.port,"username":body.username,"encrypted_password":password,"ca_pem":body.ca_pem,"service_role":body.service_role})
    with db() as conn:
        row = conn.execute(f"INSERT INTO crm_router_inventory(id,label,host,port,service_role,username,encrypted_password,ca_pem) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {PUBLIC}", (router_id,body.label,body.host,body.port,body.service_role,body.username,password,body.ca_pem)).fetchone()
        audit(conn,router_id,actor["username"],"create")
        return row

@api.put("/{router_id}")
def edit(router_id: str, body: RouterInput, actor=Depends(admin)):
    target(body.host,body.port)
    context(body.ca_pem)
    with db() as conn:
        old = conn.execute("SELECT * FROM crm_router_inventory WHERE id=%s FOR UPDATE",(router_id,)).fetchone()
        if not old:
            raise HTTPException(404,"Router not found")
        if body.password is None and (body.host,body.port,body.username,body.ca_pem) != (old["host"],old["port"],old["username"],old["ca_pem"]):
            raise HTTPException(422,"Re-enter password when connection or trust settings change")
        password = encrypted(body,old["encrypted_password"])
        row = conn.execute(f"UPDATE crm_router_inventory SET label=%s,host=%s,port=%s,service_role=%s,username=%s,encrypted_password=%s,ca_pem=%s WHERE id=%s RETURNING {PUBLIC}",(body.label,body.host,body.port,body.service_role,body.username,password,body.ca_pem,router_id)).fetchone()
        audit(conn,router_id,actor["username"],"update")
        return row

@api.get("/{router_id}/ca")
def certificate(router_id: str):
    with db() as conn:
        row = conn.execute("SELECT ca_pem FROM crm_router_inventory WHERE id=%s",(router_id,)).fetchone()
    if not row:
        raise HTTPException(404,"Router not found")
    return row

@api.delete("/{router_id}")
def remove(router_id: str, actor=Depends(admin)):
    with db() as conn:
        row = conn.execute("DELETE FROM crm_router_inventory WHERE id=%s RETURNING id",(router_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Router not found")
        audit(conn,router_id,actor["username"],"delete")
    return {"deleted": True}

def check(row):
    url = target(row["host"],row["port"])
    try:
        password = cipher().decrypt(row["encrypted_password"].encode()).decode()
    except InvalidToken:
        raise HTTPException(503,"Router credentials cannot be decrypted") from None
    try:
        with RouterOS(url,row["username"],password,verify=context(row["ca_pem"])) as client:
            result = {"identity":singleton(client.identity(),("name",)), "resource":singleton(client.resource(),("version",))}
            if row["service_role"] != "nas":
                result["user_manager"] = singleton(client.settings(),("enabled","use-profiles"))
                result["users"] = projected(client.users(),(".id","name","disabled"))
                result["profiles"] = projected(client.profiles(),(".id","name","validity","starts-when"))
                result["sessions"] = projected(client.sessions(),(".id","user","started","ended","active","download","upload","uptime","calling-station-id","nas-ip-address","status"))
            return result
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401,403):
            raise HTTPException(502,"Router authentication or permissions failed") from None
        raise HTTPException(502,"Router or User Manager endpoint returned an error") from None
    except httpx.TimeoutException:
        raise HTTPException(504,"Router connection timed out") from None
    except httpx.ConnectError:
        raise HTTPException(502,"Router unreachable or TLS verification failed") from None
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,"Unexpected router response") from None

@api.post("/{router_id}/test")
def test_connection(router_id: str, actor=Depends(admin)):
    with db() as conn:
        row = conn.execute("SELECT * FROM crm_router_inventory WHERE id=%s",(router_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Router not found")
        audit(conn,router_id,actor["username"],"test_requested")
    return check(row)

import httpx
from contextlib import nullcontext
import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app import router_inventory as inv
from app.routeros import RouterOS

@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_CIDRS","192.168.171.0/24")
    monkeypatch.setenv("CRM_ROUTER_ENCRYPTION_KEY",Fernet.generate_key().decode())
    monkeypatch.setenv("CRM_ADMIN_TOKEN","a"*32)

def test_target_policy(configured):
    assert inv.target("192.168.171.1",443) == "https://192.168.171.1:443"
    for host,port in [("127.0.0.1",443),("169.254.169.254",443),("example.com",443),("192.168.171.1",80),("10.0.0.1",443)]:
        with pytest.raises(HTTPException) as exc:
            inv.target(host,port)
        assert exc.value.status_code == 422

def test_encryption_and_ca(configured):
    body = inv.RouterInput(label="lab",host="192.168.171.1",username="reader",password="private")
    encrypted = inv.encrypted(body)
    assert "private" not in encrypted
    assert inv.cipher().decrypt(encrypted.encode()) == b"private"
    assert inv.context("").check_hostname
    with pytest.raises(HTTPException):
        inv.context("invalid")

def test_access_and_validation(configured):
    client = TestClient(app)
    assert client.get("/api/crm/router-inventory").status_code == 401
    response = client.post("/api/crm/router-inventory",headers={"Authorization":"Bearer "+"a"*32},json={"password":"secret-marker"})
    assert response.status_code == 422
    assert "secret-marker" not in response.text

def test_read_only_snapshot(configured,monkeypatch):
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200,json={
            "/rest/system/identity":{"name":"lab"},
            "/rest/system/resource":{"version":"7.25.2"},
            "/rest/user-manager/user":[{"name":"demo","password":"upstream-secret"}],
            "/rest/user-manager/profile":[{"name":"monthly"}],
        }[request.url.path])
    monkeypatch.setattr(inv,"RouterOS",lambda *a,**kw: RouterOS(*a,**kw,transport=httpx.MockTransport(handler)))
    row = {"host":"192.168.171.1","port":443,"username":"reader","encrypted_password":inv.cipher().encrypt(b"private").decode(),"ca_pem":"","service_role":"both"}
    result = inv.check(row)
    assert result["identity"] == {"name":"lab"}
    assert result["users"] == [{"name":"demo"}]


def test_preflight_guards(configured, monkeypatch):
    client = TestClient(app)
    path = "/api/crm/router-inventory/preflight"
    headers = {"Authorization": "Bearer " + "a"*32}
    calls = []
    def connect(*args, **kwargs):
        calls.append(args)
        raise TimeoutError()
    monkeypatch.setattr(inv.socket, "create_connection", connect)
    assert client.post(path, json={"host":"192.168.171.1"}).status_code == 401
    assert client.post(path, headers=headers, json={"host":"127.0.0.1"}).status_code == 422
    assert client.post(path, headers=headers, json={"host":"192.168.171.1","ca_pem":"invalid"}).status_code == 422
    assert not calls
    assert client.post(path, headers=headers, json={"host":"192.168.171.1"}).status_code == 504
    assert calls == [(("192.168.171.1",443),)]


def test_user_manager_crud_routes(configured, monkeypatch):
    client = TestClient(app)
    headers = {"Authorization": "Bearer " + "a"*32}
    calls = []
    class FakeRouter:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def users(self): return [{".id": "*1", "name": "demo", "disabled": False, "password": "never-return"}]
        def create_user(self, payload):
            calls.append(("create", payload))
        def update_user(self, user_id, payload):
            calls.append(("update", user_id, payload))
        def delete_user(self, user_id):
            calls.append(("delete", user_id))
    monkeypatch.setattr(inv, "router_client", lambda row: FakeRouter())
    monkeypatch.setattr(inv, "db", lambda: nullcontext(object()))
    monkeypatch.setattr(inv, "audit", lambda *args: None)
    monkeypatch.setattr(inv, "audit", lambda *args: None)
    monkeypatch.setattr(inv, "get_inventory_row", lambda router_id: {
        "host": "192.168.171.1", "port": 443, "username": "reader",
        "encrypted_password": inv.cipher().encrypt(b"private").decode(),
        "ca_pem": "", "service_role": "both"
    })
    base = "/api/crm/router-inventory/lab/users"
    assert client.get(base, headers=headers).json() == [
        {".id": "*1", "name": "demo", "disabled": False}
    ]
    created = client.post(base, headers=headers, json={
        "name": "new_user", "password": "user-secret", "customer": "admin"
    })
    assert created.status_code == 201
    assert "user-secret" not in created.text
    assert calls[0][0] == "create"
    assert calls[0][1]["password"] == "user-secret"
    updated = client.patch(base + "/%2A1", headers=headers, json={"disabled": True})
    assert updated.status_code == 200
    assert calls[1] == ("update", "*1", {"disabled": True})
    deleted = client.delete(base + "/%2A1", headers=headers)
    assert deleted.status_code == 200
    assert calls[2] == ("delete", "*1")
    assert client.post(base, json={"name": "x", "password": "x"}).status_code == 401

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
            "/rest/user-manager":{"enabled":"yes","use-profiles":"yes"},
            "/rest/user-manager/user":[{"name":"demo","password":"upstream-secret"}],
            "/rest/user-manager/profile":[{"name":"monthly"}],
            "/rest/user-manager/session":[{"user":"demo","active":"yes","download":"1024","upload":"512"}],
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
        def settings(self): return {"enabled":"yes","use-profiles":"yes"}
        def users(self): return [{".id": "*1", "name": "demo", "disabled": False, "password": "never-return"}]
        def monitor_user(self, username): return [{"name":username,"total-download":"1024","total-upload":"512","active-sessions":"1","actual-profile":"monthly"}]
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
        "name": "new_user", "password": "user-secret", "group": "default"
    })
    assert created.status_code == 201
    assert "user-secret" not in created.text
    assert calls[0][0] == "create"
    assert calls[0][1]["password"] == "user-secret"
    updated = client.patch(base + "/%2A1", headers=headers, json={"disabled": True})
    assert updated.status_code == 200
    assert calls[1] == ("update", "*1", {"disabled": "yes"})
    deleted = client.delete(base + "/%2A1", headers=headers)
    assert deleted.status_code == 200
    assert calls[2] == ("delete", "*1")
    assert client.post(base, json={"name": "x", "password": "x"}).status_code == 401


def test_profile_limitation_and_assignment_routes(configured, monkeypatch):
    client = TestClient(app)
    headers = {"Authorization": "Bearer " + "a"*32}
    calls = []
    class FakeRouter:
        def settings(self): return {"enabled":"yes","use-profiles":"yes"}
        def profiles(self): return [{".id":"*p1","name":"monthly","validity":"30d"}]
        def limitations(self): return [{".id":"*l1","name":"monthly-cap","download-limit":"10737418240"}]
        def profile_limitations(self): return [{".id":"*pl1","profile":"monthly","limitation":"monthly-cap"}]
        def user_profiles(self, username=None): return [{".id":"*up1","user":username or "demo","profile":"monthly","state":"running"}]
        def create_profile(self, payload): calls.append(("profile",payload)); return {"name":payload["name"]}
        def update_profile(self, item_id, payload): calls.append(("profile_patch",item_id,payload)); return {}
        def delete_profile(self, item_id): calls.append(("profile_delete",item_id))
        def create_limitation(self, payload): calls.append(("limitation",payload)); return {}
        def update_limitation(self, item_id, payload): calls.append(("limitation_patch",item_id,payload)); return {}
        def delete_limitation(self, item_id): calls.append(("limitation_delete",item_id))
        def create_profile_limitation(self, payload): calls.append(("profile_limitation",payload)); return {}
        def delete_profile_limitation(self, item_id): calls.append(("profile_limitation_delete",item_id))
        def activate_user_profile(self, item_id): calls.append(("activate",item_id))
        def assign_profile(self, username, profile): calls.append(("assign",username,profile)); return {}
        def delete_user_profile(self, item_id): calls.append(("unassign",item_id))
    fake = FakeRouter()
    monkeypatch.setattr(inv, "_call", lambda router_id, operation: operation(fake))
    monkeypatch.setattr(inv, "db", lambda: nullcontext(object()))
    monkeypatch.setattr(inv, "audit", lambda *args: None)
    base = "/api/crm/router-inventory/lab"
    assert client.get(base+"/profiles",headers=headers).json()[0]["name"] == "monthly"
    assert client.get(base+"/limitations",headers=headers).json()[0]["name"] == "monthly-cap"
    assert client.get(base+"/profile-limitations",headers=headers).json()[0]["profile"] == "monthly"
    assert client.get(base+"/user-profiles?username=demo",headers=headers).json()[0]["user"] == "demo"
    assert client.post(base+"/profiles",headers=headers,json={"name":"monthly","validity":"30d"}).status_code == 201
    assert calls[-1] == ("profile",{"name":"monthly","name-for-users":"","comment":"","starts-when":"assigned","validity":"30d","override-shared-users":"off"})
    assert client.patch(base+"/profiles/%2Ap1",headers=headers,json={"validity":"60d"}).status_code == 200
    assert client.delete(base+"/profiles/%2Ap1",headers=headers).status_code == 200
    assert client.post(base+"/limitations",headers=headers,json={"name":"monthly-cap","download_limit":1024}).status_code == 201
    assert calls[-1][1]["download-limit"] == 1024
    assert client.post(base+"/profile-limitations",headers=headers,json={"profile":"monthly","limitation":"monthly-cap"}).status_code == 201
    assert calls[-1][1]["from-time"] == "00:00:00"
    assert client.post(base+"/users/demo/profiles",headers=headers,json={"profile":"monthly"}).status_code == 201
    assert calls[-1] == ("assign","demo","monthly")
    assert client.post(base+"/user-profiles/%2Aup1/activate",headers=headers).status_code == 200
    assert calls[-1] == ("activate","*up1")
    assert client.delete(base+"/user-profiles/%2Aup1",headers=headers).status_code == 200
    assert client.post(base+"/profiles",headers=headers,json={"name":"bad/name"}).status_code == 422
    assert client.post(base+"/users/demo/profiles",json={"profile":"monthly"}).status_code == 401


def test_routeros_user_manager_methods_use_rest_verbs():
    requests = []
    def handler(request):
        requests.append((request.method,request.url.path))
        if request.method == "GET":
            if request.url.path.endswith("/user-manager"):
                return httpx.Response(200,json={"enabled":"yes","use-profiles":"yes"})
            if request.url.path.endswith("/session"):
                return httpx.Response(200,json=[])
            if request.url.path == "/rest/user-manager/user":
                return httpx.Response(200,json=[{".id":"*1","name":"demo","disabled":"no"}])
            return httpx.Response(200,json={".id":"*1"})
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.url.path.endswith("/user-manager/user/monitor"):
            assert request.read().find(b'"numbers":"*1"') >= 0
            return httpx.Response(200,json=[{"name":"demo","total-download":"1024","total-upload":"512"}])
        return httpx.Response(200,json={".id":"*1"})
    with RouterOS("https://lab.invalid","reader","secret",transport=httpx.MockTransport(handler)) as client:
        assert client.settings()["enabled"] == "yes"
        client.create_profile({"name":"monthly","validity":"30d"})
        client.update_profile("*1",{"validity":"60d"})
        client.delete_profile("*1")
        client.create_limitation({"name":"monthly-cap","download-limit":1024})
        client.create_profile_limitation({"profile":"monthly","limitation":"monthly-cap"})
        client.assign_profile("demo","monthly")
        client.activate_user_profile("*1")
        client.monitor_user("demo")
        client.delete_user_profile("*1")
        assert client.sessions() == []
    assert ("GET","/rest/user-manager") in requests
    assert ("PUT","/rest/user-manager/profile") in requests
    assert ("PATCH","/rest/user-manager/profile/*1") in requests
    assert ("DELETE","/rest/user-manager/profile/*1") in requests
    assert ("PUT","/rest/user-manager/limitation") in requests
    assert ("PUT","/rest/user-manager/profile-limitation") in requests
    assert ("PUT","/rest/user-manager/user-profile") in requests
    assert ("POST","/rest/user-manager/user-profile/activate-user-profile") in requests
    assert ("POST","/rest/user-manager/user/monitor") in requests
    assert ("DELETE","/rest/user-manager/user-profile/*1") in requests


@pytest.mark.parametrize(("settings", "expected_status"), [
    ({"enabled": "no", "use-profiles": "yes"}, 409),
    ([{"enabled": "yes", "use-profiles": "no"}], 409),
    ([], 502),
])
def test_profile_assignment_and_activation_require_profile_mode(configured, monkeypatch, settings, expected_status):
    requests = []
    def handler(request):
        requests.append((request.method, request.url.path))
        assert request.method == "GET"
        return httpx.Response(200, json=settings)

    monkeypatch.setattr(inv, "get_inventory_row", lambda router_id: {})
    monkeypatch.setattr(inv, "router_client", lambda row: RouterOS(
        "https://lab.invalid", "reader", "secret", transport=httpx.MockTransport(handler)
    ))
    client = TestClient(app)
    headers = {"Authorization": "Bearer " + "a"*32}
    base = "/api/crm/router-inventory/lab"
    assert client.post(base + "/users/TEST-user/profiles", headers=headers,
                       json={"profile": "TEST-profile"}).status_code == expected_status
    assert client.post(base + "/user-profiles/%2A1/activate",
                       headers=headers).status_code == expected_status
    assert requests == [("GET", "/rest/user-manager")] * 2


@pytest.mark.parametrize("value", ["", ".", "..", "invalid value"])
def test_adapter_rejects_invalid_record_ids_before_requests(value):
    def handler(request):
        pytest.fail("invalid RouterOS record ID reached the transport")

    with RouterOS("https://lab.invalid", "reader", "secret",
                  transport=httpx.MockTransport(handler)) as client:
        for action in (client.delete_user, client.delete_profile, client.delete_limitation,
                       client.delete_profile_limitation, client.delete_user_profile):
            with pytest.raises(ValueError, match="Invalid RouterOS record ID"):
                action(value)

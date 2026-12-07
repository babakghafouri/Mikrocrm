import json
import httpx
from fastapi.testclient import TestClient
from app.main import app
from app.routeros import RouterOS
from app import router_api

def config(monkeypatch, tmp_path):
    p = tmp_path / "routers.json"
    p.write_text(json.dumps([{"id":"lab","label":"Lab","url":"https://lab.invalid","username":"reader","password":"test-secret"}]))
    monkeypatch.setenv("CRM_ROUTERS_FILE", str(p))
    monkeypatch.setenv("CRM_ADMIN_TOKEN", "a"*32)
    return {"Authorization": "Bearer "+"a"*32}

def test_list_and_auth(monkeypatch, tmp_path):
    headers = config(monkeypatch,tmp_path)
    client = TestClient(app)
    assert client.get("/api/crm/routers").status_code == 401
    assert client.get("/api/crm/routers",headers=headers).json() == [{"id":"lab","label":"Lab"}]
    assert client.get("/api/crm/routers/missing/snapshot",headers=headers).status_code == 404

def test_snapshot_redacts_and_reads_only(monkeypatch,tmp_path):
    headers = config(monkeypatch,tmp_path)
    def handler(req):
        assert req.method == "GET"
        assert ".proplist" in req.url.params
        rows = {"/rest/system/identity":{"name":"Lab","password":"hidden"},
                "/rest/system/resource":{"version":"7.25"},
                "/rest/user-manager/user":[{"name":"demo","password":"hidden"}],
                "/rest/user-manager/profile":[{"name":"monthly","validity":"30d"}]}
        return httpx.Response(200,json=rows[req.url.path])
    monkeypatch.setattr(router_api,"RouterOS",lambda *a: RouterOS(*a,transport=httpx.MockTransport(handler)))
    response = TestClient(app).get("/api/crm/routers/lab/snapshot",headers=headers)
    assert response.status_code == 200
    assert response.json()["users"] == [{"name":"demo"}]
    assert response.json()["resource"] == {"version":"7.25"}
    assert "hidden" not in response.text

def test_upstream_error_sanitized(monkeypatch,tmp_path):
    headers = config(monkeypatch,tmp_path)
    monkeypatch.setattr(router_api,"RouterOS",lambda *a: RouterOS(*a,transport=httpx.MockTransport(lambda req: httpx.Response(403,text="private upstream detail"))))
    response = TestClient(app).get("/api/crm/routers/lab/snapshot",headers=headers)
    assert response.status_code == 502
    assert "private upstream detail" not in response.text

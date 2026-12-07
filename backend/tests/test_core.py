from fastapi.testclient import TestClient
from app.main import app

def test_auth_required(monkeypatch):
    monkeypatch.setenv("CRM_ADMIN_TOKEN", "a"*32)
    assert TestClient(app).get("/api/crm/customers").status_code == 401

def test_short_token_rejected(monkeypatch):
    monkeypatch.setenv("CRM_ADMIN_TOKEN", "short")
    assert TestClient(app).get("/api/crm/customers", headers={"Authorization":"Bearer short"}).status_code == 401

def test_bad_plan(monkeypatch):
    monkeypatch.setenv("CRM_ADMIN_TOKEN", "a"*32)
    assert TestClient(app).post("/api/crm/plans", headers={"Authorization":"Bearer "+"a"*32}, json={"name":"Test","profile":"test","price":-1,"duration_days":30}).status_code == 422

"""Opt-in integration test against a disposable PostgreSQL database."""
import os
from uuid import uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg import sql

from app.main import app
from app import router_inventory as inv

BASE = "/api/crm/router-inventory"


@pytest.fixture
def pg(monkeypatch):
    dsn = os.getenv("CRM_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set CRM_TEST_DATABASE_URL to a disposable test database")
    schema = "test_inventory_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("DATABASE_URL", psycopg.conninfo.make_conninfo(
                dsn, options="-c search_path=" + schema))
            monkeypatch.setenv("CRM_ROUTER_ALLOWED_CIDRS", "192.168.171.1/32")
            monkeypatch.setenv("CRM_ROUTER_ENCRYPTION_KEY", Fernet.generate_key().decode())
            monkeypatch.setenv("CRM_JWT_SECRET", "integration-only-jwt-secret-" + uuid4().hex)
            monkeypatch.setenv("CRM_ADMIN_TOKEN", "")
            monkeypatch.setenv("CRM_BOOTSTRAP_ADMIN_USERNAME", "integration-admin")
            monkeypatch.setenv("CRM_BOOTSTRAP_ADMIN_PASSWORD", "integration-only-password")
            with TestClient(app) as client:
                login = client.post("/api/auth/login", json={
                    "username": "integration-admin", "password": "integration-only-password"})
                assert login.status_code == 200
                headers = {"Authorization": "Bearer " + login.json()["access_token"]}
                yield client, headers
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_inventory_lifecycle(pg, monkeypatch):
    client, headers = pg
    payload = {"label": "lab", "host": "192.168.171.1", "port": 443,
               "service_role": "both", "username": "reader", "password": "test-secret"}
    assert client.get(BASE).status_code == 401
    def unreachable(row):
        raise HTTPException(504, "Router connection timed out")
    monkeypatch.setattr(inv, "check", unreachable)
    assert client.post(BASE, headers=headers, json=payload).status_code == 504
    assert client.get(BASE, headers=headers).json() == []
    def verified(row):
        assert inv.cipher().decrypt(row["encrypted_password"].encode()).decode() == payload["password"]
        return {"identity": {"name": row.get("label", "lab")}}
    monkeypatch.setattr(inv, "check", verified)
    created = client.post(BASE, headers=headers, json=payload)
    assert created.status_code == 201, created.text
    assert "test-secret" not in created.text
    assert "encrypted_password" not in created.json()
    router_id = created.json()["id"]
    path = BASE + "/" + router_id
    listed = client.get(BASE, headers=headers)
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()] == [router_id]
    with inv.db() as conn:
        stored = conn.execute("SELECT encrypted_password FROM crm_router_inventory WHERE id=%s",
                              (router_id,)).fetchone()["encrypted_password"]
        assert stored != payload["password"]
        assert inv.cipher().decrypt(stored.encode()).decode() == payload["password"]
    assert client.put(path, headers=headers, json={**payload, "password": None, "label": "updated"}).status_code == 200
    assert client.put(path, headers=headers, json={**payload, "password": None, "username": "other"}).status_code == 422
    assert client.post(BASE, headers=headers, json={**payload, "host": "127.0.0.1"}).status_code == 422
    assert client.get(path + "/ca", headers=headers).json() == {"ca_pem": ""}
    monkeypatch.setattr(inv, "check", lambda row: {"identity": {"name": row["label"]}})
    checked = client.post(path + "/test", headers=headers)
    assert checked.status_code == 200
    assert checked.json()["identity"]["name"] == "updated"
    staff = client.post("/api/auth/users", headers=headers, json={
        "username": "integration-staff", "password": "integration-staff-password", "role": "support"})
    assert staff.status_code in (200, 201)
    login = client.post("/api/auth/login", json={
        "username": "integration-staff", "password": "integration-staff-password"})
    assert login.status_code == 200
    restricted = {"Authorization": "Bearer " + login.json()["access_token"]}
    assert client.get(BASE, headers=restricted).status_code == 403
    assert client.delete(path, headers=restricted).status_code == 403
    assert client.delete(path, headers=headers).status_code == 200
    assert client.get(BASE, headers=headers).json() == []
    assert client.delete(path, headers=headers).status_code == 404
    with inv.db() as conn:
        events = conn.execute("SELECT action FROM crm_router_audit WHERE router_id=%s ORDER BY id",
                              (router_id,)).fetchall()
        assert [event["action"] for event in events] == ["create", "update", "test_requested", "delete"]

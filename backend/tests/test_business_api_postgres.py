"""PostgreSQL integration coverage for plans, sales, reseller balances and subscriptions."""
import os
from uuid import uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg import sql

from app.main import app
from app import business_api as biz
from app.auth import verify_password

@pytest.fixture
def crm(monkeypatch):
    dsn = os.getenv("CRM_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set CRM_TEST_DATABASE_URL to a disposable test database")
    schema = "test_business_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("DATABASE_URL", psycopg.conninfo.make_conninfo(dsn, options="-c search_path=" + schema))
            monkeypatch.setenv("CRM_ROUTER_ALLOWED_CIDRS", "192.168.171.1/32")
            monkeypatch.setenv("CRM_ROUTER_ENCRYPTION_KEY", Fernet.generate_key().decode())
            monkeypatch.setenv("CRM_JWT_SECRET", "integration-only-jwt-secret-" + uuid4().hex)
            monkeypatch.setenv("CRM_ADMIN_TOKEN", "")
            monkeypatch.setenv("CRM_BOOTSTRAP_ADMIN_USERNAME", "business-admin")
            monkeypatch.setenv("CRM_BOOTSTRAP_ADMIN_PASSWORD", "integration-only-password")
            with TestClient(app) as client:
                login = client.post("/api/auth/login", json={"username":"business-admin","password":"integration-only-password"})
                assert login.status_code == 200
                headers = {"Authorization":"Bearer "+login.json()["access_token"]}
                yield client, headers
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

def test_plan_sale_payment_subscription_and_accounting(crm, monkeypatch):
    client, headers = crm
    failed_login = client.post("/api/auth/login",json={
        "username":"business-admin","password":"incorrect-password"})
    assert failed_login.status_code == 401
    audit_user = client.post("/api/auth/users",headers=headers,json={
        "username":"auditstaff","password":"audit-staff-password-123","role":"support"})
    assert audit_user.status_code == 201, audit_user.text
    class FakeRouter:
        created_users = []
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def settings(self): return {"enabled":"yes","use-profiles":"yes"}
        def users(self): return [{"name":"subscriber01"}]+[{"name":x} for x in self.created_users]
        def create_user(self, payload): self.created_users.append(payload["name"])
        def profiles(self): return [{"name":"basic-30d"}]
        def assign_profile(self, username, profile):
            assert username in ("subscriber01","agent_created_user")
            assert profile=="basic-30d"
            return [{".id":"*up1","user":username,"profile":profile,"end-time":"2026-12-31 23:59:59","state":"running"}]
        def user_profiles(self, username=None):
            return [{".id":"*up1","user":username,"profile":"basic-30d","end-time":"2026-12-31 23:59:59","state":"running"}]
        def delete_user_profile(self, assignment_id): return None
    monkeypatch.setattr(biz, "_plan_profile_exists", lambda *args: None)
    monkeypatch.setattr(biz, "router_client", lambda row: FakeRouter())
    with biz.db() as conn:
        conn.execute(
            """INSERT INTO crm_router_inventory(id,label,host,port,service_role,username,encrypted_password,ca_pem)
               VALUES ('router1','Test router','192.168.171.1',443,'both','api','encrypted','')"""
        )
        conn.execute(
            "INSERT INTO crm_router_audit(router_id,actor,action) VALUES ('router1','business-admin','test_requested')"
        )
    customer = client.post("/api/crm/customers",headers=headers,json={"name":"Customer One","phone":"09120000000"})
    assert customer.status_code == 201
    customer_id = customer.json()["id"]
    plan = client.post("/api/crm/business/plans",headers=headers,json={
        "router_id":"router1","name":"30 Day Basic","profile":"basic-30d",
        "price":100000,"duration_days":30,"currency":"IRR"})
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["id"]
    router_user = client.post("/api/crm/business/plans/"+str(plan_id)+"/users",headers=headers,json={
        "name":"admin_created_user","password":"a-secure-user-password","group":"default","shared_users":1})
    assert router_user.status_code == 201, router_user.text
    assert "a-secure-user-password" not in router_user.text

    partial = client.post("/api/crm/business/sales",headers=headers,json={
        "customer_id":customer_id,"plan_id":plan_id,"router_username":"subscriber01",
        "paid":40000,"idempotency_key":"sale-partial-key-0001"})
    assert partial.status_code == 201, partial.text
    assert partial.json()["status"] == "pending_payment"
    sale_id = partial.json()["id"]
    # Later plan edits must not change an already invoiced plan or its payment response.
    changed = client.patch(f"/api/crm/business/plans/{plan_id}", headers=headers, json={
        "profile":"new-profile", "name":"New plan", "duration_days":60, "currency":"EUR",
    })
    assert changed.status_code == 200
    paid = client.post(f"/api/crm/business/sales/{sale_id}/payments",headers=headers,json={
        "amount":60000,"method":"cash","reference":"cash desk",
        "idempotency_key":"payment-rest-key-0001"})
    assert paid.status_code == 201, paid.text
    assert paid.json()["status"] == "active"
    assert (paid.json()["profile_name"], paid.json()["plan_name"],
            paid.json()["duration_days"], paid.json()["currency"]) == ("basic-30d", "30 Day Basic", 30, "IRR")
    restored = client.patch(f"/api/crm/business/plans/{plan_id}", headers=headers, json={
        "profile":"basic-30d", "name":"30 Day Basic", "duration_days":30, "currency":"IRR",
    })
    assert restored.status_code == 200
    payment_url = f"/api/crm/business/sales/{sale_id}/payments"
    payment_payload = {
        "amount":60000,"method":"cash","reference":"cash desk",
        "idempotency_key":"payment-rest-key-0001",
    }
    replay = client.post(payment_url, headers=headers, json=payment_payload)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == sale_id
    assert replay.json()["paid"] == 100000
    assert replay.json()["status"] == "active"
    for change in ({"method": "pos"}, {"reference": "other receipt"}, {"amount": 59999}):
        conflict = client.post(payment_url, headers=headers, json={**payment_payload, **change})
        assert conflict.status_code == 409, conflict.text
    with biz.db() as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM crm_payments WHERE sale_id=%s", (sale_id,)
        ).fetchone()["n"] == 2  # initial payment plus one manual payment
    repeated = client.post("/api/crm/business/sales",headers=headers,json={
        "customer_id":customer_id,"plan_id":plan_id,"router_username":"subscriber01",
        "paid":40000,"idempotency_key":"sale-partial-key-0001"})
    assert repeated.status_code == 201
    assert repeated.json()["id"] == sale_id
    assert repeated.json()["status"] == "active"
    changed_plan = client.patch("/api/crm/business/plans/"+str(plan_id),headers=headers,json={"profile":"changed-profile","currency":"EUR"})
    assert changed_plan.status_code == 200
    snapshot_sale = client.get("/api/crm/business/sales",headers=headers).json()[0]
    assert snapshot_sale["currency"] == "IRR"
    snapshot_subscriptions = client.get("/api/crm/business/subscriptions",headers=headers).json()
    assert snapshot_subscriptions[0]["profile_name"] == "basic-30d"
    restored_plan = client.patch("/api/crm/business/plans/"+str(plan_id),headers=headers,json={"profile":"basic-30d","currency":"IRR"})
    assert restored_plan.status_code == 200
    subscriptions = client.get("/api/crm/business/subscriptions",headers=headers)
    assert subscriptions.status_code == 200
    assert len(subscriptions.json()) == 1
    assert subscriptions.json()[0]["assignment_id"] == "*up1"
    synced = client.post("/api/crm/business/subscriptions/"+str(subscriptions.json()[0]["id"])+"/sync",headers=headers)
    assert synced.status_code == 200
    assert synced.json()["state"] == "running"

    reseller = client.post("/api/crm/business/resellers",headers=headers,json={
        "username":"agent01","password":"very-strong-password-123",
        "name":"Agent One","phone":"09121111111","commission_bps":500})
    assert reseller.status_code == 201, reseller.text
    reseller_id = reseller.json()["id"]
    credit = client.post(f"/api/crm/business/resellers/{reseller_id}/credit",headers=headers,json={
        "amount":100000,"description":"Initial credit","idempotency_key":"reseller-credit-key-01"})
    assert credit.status_code == 201, credit.text
    replayed_credit = client.post(f"/api/crm/business/resellers/{reseller_id}/credit",headers=headers,json={
        "amount":100000,"description":"Initial credit","idempotency_key":"reseller-credit-key-01"})
    assert replayed_credit.status_code == 201, replayed_credit.text
    assert replayed_credit.json()["id"] == credit.json()["id"]
    changed_credit_amount = client.post(f"/api/crm/business/resellers/{reseller_id}/credit",headers=headers,json={
        "amount":100001,"description":"Initial credit","idempotency_key":"reseller-credit-key-01"})
    assert changed_credit_amount.status_code == 409
    changed_credit_description = client.post(f"/api/crm/business/resellers/{reseller_id}/credit",headers=headers,json={
        "amount":100000,"description":"Different reason","idempotency_key":"reseller-credit-key-01"})
    assert changed_credit_description.status_code == 409
    reseller_login = client.post("/api/auth/login",json={"username":"agent01","password":"very-strong-password-123"})
    assert reseller_login.status_code == 200
    reseller_headers = {"Authorization":"Bearer "+reseller_login.json()["access_token"]}
    assert client.get("/api/auth/me",headers=reseller_headers).json()["role"] == "reseller"
    reseller_customer_list = client.get("/api/crm/customers",headers=reseller_headers)
    assert reseller_customer_list.status_code == 200
    assert reseller_customer_list.json() == []
    reseller_customer = client.post("/api/crm/customers",headers=reseller_headers,json={"name":"Agent Customer","phone":"09123333333"})
    assert reseller_customer.status_code == 201
    reseller_customer_id = reseller_customer.json()["id"]
    assert client.get("/api/crm/business/plans",headers=reseller_headers).status_code == 200
    assert client.get("/api/crm/router-inventory",headers=reseller_headers).status_code == 403
    assert client.get("/api/crm/business/resellers/me",headers=reseller_headers).status_code == 200
    assert client.get("/api/crm/business/resellers",headers=reseller_headers).status_code == 403
    reseller_router_user = client.post("/api/crm/business/plans/"+str(plan_id)+"/users",headers=reseller_headers,json={
        "name":"agent_created_user","password":"another-secure-user-password","group":"default","shared_users":1})
    assert reseller_router_user.status_code == 201, reseller_router_user.text
    assert "another-secure-user-password" not in reseller_router_user.text
    euro_plan = client.post("/api/crm/business/plans",headers=headers,json={
        "router_id":"router1","name":"Euro Plan","profile":"basic-30d",
        "price":10,"duration_days":30,"currency":"EUR"})
    assert euro_plan.status_code == 201
    mismatched_user = client.post("/api/crm/business/plans/"+str(euro_plan.json()["id"])+"/users",headers=reseller_headers,json={
        "name":"wrong_currency_user","password":"another-secure-user-password","group":"default","shared_users":1})
    assert mismatched_user.status_code == 409
    currency_mismatch = client.post("/api/crm/business/sales",headers=reseller_headers,json={
        "customer_id":reseller_customer_id,"plan_id":euro_plan.json()["id"],
        "router_username":"subscriber01","paid":10,"idempotency_key":"reseller-currency-check-01"})
    assert currency_mismatch.status_code == 409
    forbidden_sale = client.post("/api/crm/business/sales",headers=reseller_headers,json={
        "customer_id":customer_id,"plan_id":plan_id,"router_username":"subscriber01",
        "paid":100000,"idempotency_key":"reseller-forbidden-sale-001"})
    assert forbidden_sale.status_code == 403
    reseller_sale = client.post("/api/crm/business/sales",headers=headers,json={
        "customer_id":reseller_customer_id,"plan_id":plan_id,"router_username":"agent_created_user",
        "paid":100000,"reseller_id":reseller_id,"idempotency_key":"reseller-sale-key-0001"})
    assert reseller_sale.status_code == 201, reseller_sale.text
    assert reseller_sale.json()["status"] == "active"
    with biz.db() as conn:
        commission_entry = conn.execute(
            "SELECT idempotency_key,delta FROM crm_reseller_ledger WHERE sale_id=%s AND entry_type='commission'",
            (reseller_sale.json()["id"],),
        ).fetchone()
    commission_key_collision = client.post(f"/api/crm/business/resellers/{reseller_id}/credit",headers=headers,json={
        "amount":commission_entry["delta"],"description":"Collision attempt",
        "idempotency_key":commission_entry["idempotency_key"]})
    assert commission_key_collision.status_code == 409
    ledger = client.get(f"/api/crm/business/resellers/{reseller_id}/ledger",headers=headers)
    assert ledger.status_code == 200
    assert [x["entry_type"] for x in ledger.json()] == ["commission","sale_debit","credit"]
    low_credit_sale = client.post("/api/crm/business/sales",headers=reseller_headers,json={
        "customer_id":reseller_customer_id,"plan_id":plan_id,"router_username":"subscriber01",
        "paid":100000,"idempotency_key":"reseller-sale-key-0002"})
    assert low_credit_sale.status_code == 201
    assert low_credit_sale.json()["status"] == "pending_credit"
    added_credit = client.post(f"/api/crm/business/resellers/{reseller_id}/credit",headers=headers,json={
        "amount":100000,"description":"Top-up for next sale","idempotency_key":"reseller-credit-key-02"})
    assert added_credit.status_code == 201
    retry = client.post(f"/api/crm/business/sales/{low_credit_sale.json()['id']}/provision",headers=reseller_headers)
    assert retry.status_code == 200
    assert retry.json()["status"] == "active"
    summary = client.get("/api/crm/business/accounting/summary",headers=headers)
    assert summary.status_code == 200
    assert summary.json()["sales"][0]["sale_count"] == 3
    assert summary.json()["sales"][0]["received"] == 300000
    assert summary.json()["sales"][0]["receivable"] == 0
    assert summary.json()["reseller_wallet_balances"][0]["currency"] == "IRR"
    assert client.get("/api/crm/business/accounting/ledger",headers=headers).status_code == 200
    ranged = client.get("/api/crm/business/accounting/summary?start_date=2000-01-01&end_date=2099-12-31",headers=headers)
    assert ranged.status_code == 200
    assert ranged.json()["sales"][0]["sale_count"] == 3
    assert client.get("/api/crm/business/accounting/summary?start_date=2099-01-01&end_date=2000-01-01",headers=headers).status_code == 422
    by_plan = client.get("/api/crm/business/reports/sales-by-plan",headers=headers)
    assert by_plan.status_code == 200
    assert by_plan.json()[0]["sales"] == 3
    performance = client.get("/api/crm/business/reports/reseller-performance",headers=headers)
    assert performance.status_code == 200
    assert performance.json()[0]["sales_amount"] == 200000
    renewed = client.post("/api/crm/business/subscriptions/1/renew",headers=headers,json={
        "paid":100000,"idempotency_key":"renew-direct-sale-key-01"})
    assert renewed.status_code == 201
    assert renewed.json()["status"] == "active"
    latest_subscriptions = client.get("/api/crm/business/subscriptions",headers=headers).json()
    renewed_sub = next(x for x in latest_subscriptions if x["sale_id"] == renewed.json()["id"])
    cancelled = client.post("/api/crm/business/subscriptions/"+str(renewed_sub["id"])+"/cancel",headers=headers)
    assert cancelled.status_code == 200
    cancelled_subs = client.get("/api/crm/business/subscriptions",headers=headers).json()
    assert next(x for x in cancelled_subs if x["id"] == renewed_sub["id"])["state"] == "cancelled"
    # Change the rate after posting commission but before provisioning fails.
    # The reversal must match the posted amount, not the current percentage.
    class FailingRouter(FakeRouter):
        def assign_profile(self, username, profile):
            with biz.db() as conn:
                conn.execute("UPDATE crm_resellers SET commission_bps=2000 WHERE id=%s", (reseller_id,))
            raise RuntimeError("synthetic router failure")

    client.post(f"/api/crm/business/resellers/{reseller_id}/credit", headers=headers, json={
        "amount":100000, "description":"Refund scenario", "idempotency_key":"reseller-credit-key-03",
    }).raise_for_status()
    monkeypatch.setattr(biz, "router_client", lambda row: FailingRouter())
    failed = client.post("/api/crm/business/sales", headers=headers, json={
        "customer_id":reseller_customer_id, "plan_id":plan_id, "router_username":"subscriber01",
        "paid":100000, "reseller_id":reseller_id, "idempotency_key":"reseller-sale-key-failure",
    })
    assert failed.status_code == 201 and failed.json()["status"] == "provisioning_failed", failed.text
    with biz.db() as conn:
        deltas = [v["delta"] for v in conn.execute(
            "SELECT delta FROM crm_reseller_ledger WHERE sale_id=%s ORDER BY id", (failed.json()["id"],)
        ).fetchall()]
    assert deltas == [-100000, 5000, 100000, -5000]

    password_change = client.post("/api/auth/change-password",headers=headers,json={
        "current_password":"integration-only-password","new_password":"integration-password-rotated"})
    assert password_change.status_code == 200
    assert client.get("/api/auth/me",headers=headers).status_code == 401
    with biz.db() as conn:
        rotated_user = conn.execute("SELECT password_hash,token_version,is_active FROM crm_users WHERE username='business-admin'").fetchone()
    assert verify_password("integration-password-rotated",rotated_user["password_hash"])
    assert rotated_user["token_version"] == 1
    assert rotated_user["is_active"] is True
    rotated_login = client.post("/api/auth/login",json={
        "username":"business-admin","password":"integration-password-rotated"})
    assert rotated_login.status_code == 200
    rotated_headers = {"Authorization":"Bearer "+rotated_login.json()["access_token"]}
    audit_response = client.get("/api/crm/business/audit?limit=500",headers=rotated_headers)
    assert audit_response.status_code == 200, audit_response.text
    events = audit_response.json()
    assert any(e["category"] == "security" and e["action"] == "login_failed" and not e["success"] for e in events)
    assert any(e["category"] == "security" and e["action"] == "password_changed" and e["success"] for e in events)
    assert any(e["category"] == "security" and e["action"] == "user_created" for e in events)
    assert any(e["category"] == "business" and e["action"] == "sale_create" for e in events)
    assert any(e["category"] == "router" and e["action"] == "test_requested" for e in events)
    assert client.get("/api/crm/business/audit",headers=reseller_headers).status_code == 403
    assert "integration-password-rotated" not in repr(events)

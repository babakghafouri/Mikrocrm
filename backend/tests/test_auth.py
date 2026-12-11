from contextlib import contextmanager
from fastapi.testclient import TestClient
from app.auth import hash_password, verify_password, issue_token, decode_token, current_user
from app.main import app
from app.core import authorize

def test_password_hash_and_verify():
    hashed = hash_password("correct horse battery staple")
    assert hashed.startswith("scrypt$")
    assert verify_password("correct horse battery staple", hashed)
    assert not verify_password("wrong password", hashed)

def test_password_policy():
    try:
        hash_password("short")
        assert False
    except ValueError:
        assert True

def test_signed_jwt_and_tamper(monkeypatch):
    monkeypatch.setenv("CRM_JWT_SECRET", "s"*48)
    token = issue_token(7, "sales", "seller")
    assert token.count(".") == 2
    payload = decode_token(token)
    assert payload["sub"] == "7"
    assert payload["role"] == "sales"
    assert decode_token(token[:-1] + ("A" if token[-1] != "A" else "B")) is None

def test_token_requires_secret(monkeypatch):
    monkeypatch.delenv("CRM_JWT_SECRET", raising=False)
    assert decode_token("bad.token") is None

def test_login_is_not_open_to_invalid_user_and_records_failure(monkeypatch):
    events = []
    class Cursor:
        def fetchone(self):
            return None
    class Connection:
        def execute(self, query, params=()):
            if query.startswith("INSERT INTO crm_security_audit"):
                events.append(params)
            return Cursor()
    @contextmanager
    def fake_db():
        yield Connection()
    monkeypatch.setattr("app.auth._db", fake_db)
    response = TestClient(app).post("/api/auth/login", json={"username":"seller","password":"bad"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid username or password"
    assert events and events[0][2] == "login_failed" and events[0][-1] is False

def test_sales_role_cannot_access_financial_summary(monkeypatch):
    app.dependency_overrides[authorize] = lambda: {"id": 8, "username": "seller", "role": "sales"}
    try:
        response = TestClient(app).get("/api/crm/summary")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_change_password_verifies_old_password_and_stores_hash(monkeypatch):
    old_hash = hash_password("old-password-is-long-enough")
    state = {"password_hash": old_hash}
    events = []
    class Cursor:
        def __init__(self, row): self.row = row
        def fetchone(self): return self.row
    class Connection:
        def execute(self, query, params):
            if query.startswith("SELECT password_hash"):
                return Cursor({"password_hash":state["password_hash"]})
            if query.startswith("UPDATE crm_users"):
                state["password_hash"] = params[0]
                return Cursor({"id":7,"token_version":1})
            if query.startswith("INSERT INTO crm_security_audit"):
                events.append(params)
                return Cursor(None)
            raise AssertionError("Unexpected SQL in password-change test")
    @contextmanager
    def fake_db():
        yield Connection()
    monkeypatch.setattr("app.auth._db", fake_db)
    app.dependency_overrides[current_user] = lambda: {"id":7,"username":"admin","role":"admin"}
    try:
        client = TestClient(app)
        denied = client.post("/api/auth/change-password",json={
            "current_password":"wrong-password","new_password":"new-password-is-long-enough"})
        assert denied.status_code == 401
        changed = client.post("/api/auth/change-password",json={
            "current_password":"old-password-is-long-enough","new_password":"new-password-is-long-enough"})
        assert changed.status_code == 200
        assert state["password_hash"] != "new-password-is-long-enough"
        assert verify_password("new-password-is-long-enough",state["password_hash"])
        assert [event[2] for event in events] == ["password_change_failed","password_changed"]
        assert events[0][-1] is False and events[1][-1] is True
    finally:
        app.dependency_overrides.clear()

from contextlib import contextmanager
from fastapi.testclient import TestClient
from app.auth import hash_password, verify_password, issue_token, decode_token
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

def test_login_is_not_open_to_invalid_user(monkeypatch):
    class Cursor:
        def fetchone(self):
            return None
    class Connection:
        def execute(self, *args):
            return Cursor()
    @contextmanager
    def fake_db():
        yield Connection()
    monkeypatch.setattr("app.auth._db", fake_db)
    response = TestClient(app).post("/api/auth/login", json={"username":"seller","password":"bad"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid username or password"

def test_sales_role_cannot_access_financial_summary(monkeypatch):
    app.dependency_overrides[authorize] = lambda: {"id": 8, "username": "seller", "role": "sales"}
    try:
        response = TestClient(app).get("/api/crm/summary")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()

import httpx
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.routeros import RouterOS

def test_health():
    assert TestClient(app).get("/api/health").json() == {"status":"ok"}

def test_ready_without_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert TestClient(app).get("/api/ready").status_code == 503

def test_https_required():
    with pytest.raises(ValueError):
        RouterOS("http://router.local", "user", "secret")

def test_router_mock():
    def handler(request):
        assert request.url.path == "/rest/user-manager/user"
        assert request.url.params[".proplist"] == ".id,name,disabled"
        assert request.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json=[{"name":"demo"}])
    with RouterOS("https://router.local", "user", "secret", httpx.MockTransport(handler)) as router:
        assert router.users() == [{"name":"demo"}]

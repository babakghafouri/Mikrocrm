"""Destination policy regression tests; no external network access."""
import pytest
from fastapi import HTTPException
from app import router_inventory as inv


@pytest.mark.parametrize("host,port,cidrs,ports", [
    ("192.168.171.1", 443, "", "443"),
    ("192.168.171.1", 443, "invalid", "443"),
    ("192.168.171.1", 443, "192.168.171.0/24", "invalid"),
    ("192.168.172.1", 443, "192.168.171.0/24", "443"),
    ("192.168.171.0", 443, "192.168.171.0/24", "443"),
    ("192.168.171.255", 443, "192.168.171.0/24", "443"),
    ("192.168.171.255", 443, "192.168.171.0/24,192.168.171.255/32", "443"),
    ("192.168.171.1", 8443, "192.168.171.0/24", "443"),
    ("127.0.0.1", 443, "0.0.0.0/0", "443"),
    ("169.254.169.254", 443, "0.0.0.0/0", "443"),
    ("224.0.0.1", 443, "0.0.0.0/0", "443"),
    ("0.0.0.0", 443, "0.0.0.0/0", "443"),
    ("255.255.255.255", 443, "0.0.0.0/0", "443"),
    ("localhost", 443, "0.0.0.0/0", "443"),
    ("::1", 443, "0.0.0.0/0", "443"),
    ("192.168.171.1@localhost", 443, "0.0.0.0/0", "443"),
])
def test_preflight_denied_before_socket(monkeypatch, host, port, cidrs, ports):
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_CIDRS", cidrs)
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_PORTS", ports)

    def unexpected(*args, **kwargs):
        pytest.fail("Denied destination reached network layer")

    monkeypatch.setattr(inv.socket, "create_connection", unexpected)
    with pytest.raises(HTTPException) as exc:
        inv.preflight(inv.PreflightInput(host=host, port=port))
    assert exc.value.status_code == 422


def test_explicit_alternate_port(monkeypatch):
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_CIDRS", "192.168.171.1/32")
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_PORTS", "8443")
    assert inv.target("192.168.171.1", 8443) == "https://192.168.171.1:8443"


@pytest.mark.parametrize("host", ["192.168.171.0", "192.168.171.1"])
def test_point_to_point_network(monkeypatch, host):
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_CIDRS", "192.168.171.0/31")
    monkeypatch.setenv("CRM_ROUTER_ALLOWED_PORTS", "443")
    assert inv.target(host, 443) == f"https://{host}:443"

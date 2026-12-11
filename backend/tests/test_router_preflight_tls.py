"""Real TLS handshakes against an ephemeral local test server, never a router."""
import datetime as dt
import ipaddress
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import HTTPException

from app import router_inventory as inv


def issue(name, key, issuer, issuer_key, *, ca=False, ip=None, expired=False):
    now = dt.datetime.now(dt.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    builder = (x509.CertificateBuilder().subject_name(subject)
               .issuer_name(issuer.subject if issuer else subject)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - dt.timedelta(days=3))
               .not_valid_after(now + dt.timedelta(days=-1 if expired else 3))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if ip:
        builder = builder.add_extension(x509.SubjectAlternativeName(
            [x509.IPAddress(ipaddress.ip_address(ip))]), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


@pytest.mark.parametrize("case", ["valid", "untrusted", "wrong_ip", "expired"])
def test_real_preflight_tls(case, tmp_path, monkeypatch):
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca = issue("test CA", ca_key, None, ca_key, ca=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = issue("test router", key, ca, ca_key,
                 ip="127.0.0.2" if case == "wrong_ip" else "127.0.0.1",
                 expired=case == "expired")
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    cert_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                         serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(str(cert_path), str(key_path))
    received = []
    errors = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        port = listener.getsockname()[1]

        def serve():
            try:
                raw, _ = listener.accept()
                with raw:
                    raw.settimeout(8)
                    tls = server.wrap_socket(raw, server_side=True)
                    try:
                        received.append(tls.recv(4096))
                    finally:
                        # The client closes immediately after the verified
                        # preflight response; a peer close during close_notify
                        # is benign after the handshake and empty read succeed.
                        try:
                            tls.close()
                        except BrokenPipeError:
                            pass
            except ssl.SSLError as exc:
                errors.append(exc)
            except BrokenPipeError:
                # The verified TLS client may close before close_notify is exchanged.
                pass
            except OSError as exc:
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        # Only the destination guard is replaced for this isolated loopback test.
        # Production policy rejects loopback; the actual TLS context is unchanged.
        monkeypatch.setattr(inv, "target", lambda host, port: None)
        body = inv.PreflightInput(host="127.0.0.1", port=port,
            ca_pem="" if case == "untrusted" else ca.public_bytes(serialization.Encoding.PEM).decode())
        try:
            if case == "valid":
                result = inv.preflight(body)
                assert result["tls_verified"] is True
                assert result["fingerprint_sha256"] == leaf.fingerprint(hashes.SHA256()).hex()
                assert result["expires_at"] == leaf.not_valid_after_utc.isoformat()
            else:
                with pytest.raises(HTTPException) as exc:
                    inv.preflight(body)
                assert exc.value.status_code == 422
        finally:
            thread.join(timeout=10)
        assert not thread.is_alive()
        if case == "valid":
            assert not errors
        else:
            assert not received
            assert len(errors) == 1
            assert isinstance(errors[0], ssl.SSLError)

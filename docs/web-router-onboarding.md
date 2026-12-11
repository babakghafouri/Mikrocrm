# Web router onboarding and User Manager operations

The current web-managed workflow stores router inventory in PostgreSQL, encrypts router credentials, verifies HTTPS certificates, and applies an IPv4/CIDR and port allowlist before connecting. It includes a Persian-language interface for registering and testing RouterOS devices and for controlled User Manager operations.

## Required server configuration

Set the following values outside source control:

- `CRM_ROUTER_ENCRYPTION_KEY`: a stable Fernet key. Keep a secure backup separate from PostgreSQL backups. Losing it makes stored router passwords unrecoverable; changing it requires re-encrypting existing records.
- `CRM_ROUTER_ALLOWED_CIDRS`: only the authorized router management IPs or management subnets. Prefer individual `/32` entries where practical. The application rejects a registration if the address is not in this allowlist.
- `CRM_ROUTER_ALLOWED_PORTS`: allowed HTTPS ports; defaults to `443`.

The key and CIDR allowlist intentionally fail closed when absent. Also enforce outbound network restrictions at the host/firewall layer. Router hosts must be IPv4 literals; arbitrary DNS destinations are not accepted.

## First connection

1. Configure a dedicated RouterOS API account with only the permissions required for the selected operations. Do not use the built-in full-privilege administrator.
2. Obtain the router's issuing CA certificate through a trusted, independent channel and provide it as PEM. Publicly trusted certificates can use the system trust store. A self-signed certificate must be trusted explicitly; TLS verification is never disabled.
3. Sign in with an individual CRM administrator account and register the router IP, HTTPS port, service role, API username/password, and CA.
4. The preflight checks the TLS handshake without sending RouterOS credentials and reports the verified certificate fingerprint and expiry.
5. The connection test reads identity, RouterOS version, User Manager settings, and allowlisted user/profile/session fields. It does not change router configuration.

Editing connection or trust settings requires the API password to be re-entered. Deleting a router from inventory removes the CRM inventory record; it is not a RouterOS reset.

## Current RouterOS operations

The database-backed inventory API currently exposes controlled operations for:

- User Manager users: list, create, update password/group/shared-users/comment, enable/disable, delete, and monitor aggregate usage.
- Profiles: list, create, update, and delete.
- Limitations: list, create, update, and delete speed, upload/download/transfer, uptime, and counter-reset settings.
- Profile-limitations: list, link a limitation to a profile with time/day conditions, and remove a link.
- User-profile assignments: list, assign, activate, and remove.
- Sessions: read current and historical session fields returned by User Manager.

These RouterOS write endpoints are administrator-only. A write is sent only to a router already registered in the database and passing the configured target allowlist and TLS trust checks. The application validates RouterOS record IDs before using them in REST paths.

## Sales and subscriptions

The business API links a CRM plan to an existing User Manager profile. It supports manual payment recording (cash, POS, bank transfer, or manual entry), payment idempotency, provisioning after full payment, retry, subscription synchronization, renewal, and cancellation. Reseller workflows add a single-currency prepaid wallet, sale debit, commission, and reversal entries after failed provisioning.

The application does not connect to a payment gateway. It does not silently configure the router's RADIUS/NAS clients, PPP profiles, VPN services, or firewall. Configure those separately on the router and verify the intended service-specific RADIUS settings. For accurate usage enforcement and automatic disconnects at quota limits, enable RADIUS accounting and interim updates as required by MikroTik's User Manager documentation.

## Current limitations and production gate

- No automatic certificate issuance or renewal.
- No first-connection bootstrap based only on an IP and temporary RouterOS password; the current flow requires a trusted CA and an allowlisted address.
- No automatic migration of legacy JSON router credentials into the encrypted database inventory.
- No automated RADIUS/NAS or PPP/VPN configuration workflow.
- CI tests include mocked RouterOS interactions and local TLS tests. They do not prove compatibility with a physical RouterOS 7.25.2 router.
- Production readiness still requires a lab-router acceptance run using TEST-prefixed users/profiles, followed by backup/restore verification and a controlled deployment.

Do not run write tests against real subscriber accounts. Use an isolated lab router or explicitly approved TEST-prefixed records.

Official references:
- [MikroTik REST API](https://manual.mikrotik.com/docs/developer-guides/rest-api/)
- [MikroTik User Manager](https://help.mikrotik.com/docs/spaces/ROS/pages/2555940/User+Manager)

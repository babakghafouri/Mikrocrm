# Web router onboarding (first increment)

This branch adds admin-only PostgreSQL inventory, encrypted router credentials, per-router CA trust, and a Persian UI to register/test existing HTTPS RouterOS and User Manager devices. It does not change router settings. Existing JSON-based list/snapshot endpoints are unchanged.

Before enabling the new inventory in a deployment, configure a stable, independently generated Fernet key in CRM_ROUTER_ENCRYPTION_KEY (keep it outside git, back it up securely, and never rotate it without re-encrypting records). Set CRM_ROUTER_ALLOWED_CIDRS to only the authorized router IPv4 addresses (/32 recommended) or dedicated management networks. CRM_ROUTER_ALLOWED_PORTS defaults to 443. Both key and allowlist are deliberately unset by default; new registrations fail closed. Restrict backend outbound traffic at the network layer as well.

Use the existing CRM admin account to sign in. Add the IP and HTTPS port, choose NAS, User Manager or both, enter the dedicated API credentials, and upload a CA obtained via a trusted channel (PEM format). The certificate must match the router IP. Save and test. The test is read-only and reports identity, version, and (where applicable) user/profile lists. Editing connection or trust settings requires re-entering the password. Deletion affects the CRM inventory only.

Still pending: linking separate NAS and RADIUS hosts, automatic migration from local JSON, certificate issuance/renewal, first-connection bootstrap, configuration changes and RADIUS provisioning, lab validation, and full integration tests with PostgreSQL. Do not deploy or grant write permissions to the existing production router until the corresponding review and tests are complete.

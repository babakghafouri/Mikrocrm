# Read-only RouterOS integration
The operator configures routers locally in router-config/routers.json (ignored by Git). Example placeholders:
```json
[{"id":"lab","label":"Lab","url":"https://router.example.invalid","username":"crm-reader","password":"REPLACE_LOCALLY"}]
```
Restrict file permissions to the server operator and backend container appuser (check its numeric UID before setting ownership); the directory mount is read-only. Secrets are not encrypted at rest in this prototype: use encrypted host storage and do not expose the file or send it to GitHub. Set CRM_ADMIN_TOKEN locally. Use a valid trusted HTTPS certificate and restrict the RouterOS management firewall to the CRM server. Use a dedicated group with read, api and rest-api policies; verify the exact permissions on a test device. Do not grant write or sensitive. Never disable TLS verification.

GET /api/crm/routers lists IDs and labels. GET /api/crm/routers/{id}/snapshot fetches identity, version, users and profiles with an explicit field allowlist, without returning passwords. Both require the existing admin bearer token. No endpoint accepts arbitrary origins from HTTP clients. Snapshot is live, not yet persisted or scheduled. Sessions, limits, usage, individual logins and provisioning remain future work. Real 7.25 compatibility is not verified by mocked CI.

Official REST documentation: https://manual.mikrotik.com/docs/developer-guides/rest-api/

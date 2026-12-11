# Legacy read-only RouterOS integration

This document describes the compatibility API that predates the database-backed router inventory. It is not the recommended path for new installations.

## Configuration

The legacy adapter reads a JSON file from `CRM_ROUTERS_FILE`, which defaults to `/run/mikrocrm/routers.json`. The Compose file mounts the local `./router-config` directory there as read-only. Example structure (placeholders only):

```json
[
  {
    "id": "lab",
    "label": "Lab router",
    "url": "https://192.0.2.10",
    "username": "crm-reader",
    "password": "REPLACE_LOCALLY"
  }
]
```

This legacy file stores credentials as plain text. Keep it outside version control, restrict host permissions to the server operator and backend service account, and use encrypted host storage. Never paste real credentials into an issue, commit, or log. The adapter requires HTTPS with normal certificate verification; never disable TLS verification.

## Compatibility endpoints

- `GET /api/crm/routers` lists configured router IDs and labels.
- `GET /api/crm/routers/{id}/snapshot` reads an allowlisted set of identity, version, user, and profile fields.

Both endpoints require authentication and return no router password. They do not modify RouterOS. The legacy adapter does not provide the current inventory, User Manager write operations, sales, or subscription workflows.

## Recommended replacement

For new installations, use the database-backed `/api/crm/router-inventory` workflow documented in [web-router-onboarding.md](web-router-onboarding.md). It encrypts router credentials using `CRM_ROUTER_ENCRYPTION_KEY`, enforces `CRM_ROUTER_ALLOWED_CIDRS` and `CRM_ROUTER_ALLOWED_PORTS`, and supports controlled User Manager operations. Do not migrate legacy plaintext passwords into Git or public artifacts.

## RouterOS compatibility

The CI suite uses mocks and local TLS test servers. It does not prove compatibility with a physical RouterOS 7.25.2 device. Validate against an isolated lab router before production use.

Official references:
- [MikroTik REST API](https://manual.mikrotik.com/docs/developer-guides/rest-api/)
- [MikroTik User Manager](https://help.mikrotik.com/docs/spaces/ROS/pages/2555940/User+Manager)

# MikroCRM

MikroCRM is a RouterOS 7 User Manager CRM and reseller workspace. It uses the MikroTik RouterOS HTTPS REST API, PostgreSQL, FastAPI and a React frontend. It does not integrate a payment gateway: payments are entered manually and tracked in the CRM.

## Current workflows

- Router inventory with HTTPS certificate preflight, encrypted router credentials and an IP/CIDR allowlist.
- User Manager user creation, listing, enable/disable and deletion.
- User Manager profiles, limitations, profile-limitation links and user-profile assignment.
- Customer records and plans tied to an existing User Manager profile on a selected router.
- Manual sales, partial/full payment recording, provisioning state, retry, subscription renewal and cancellation.
- Reseller login accounts, customer-portfolio isolation, a single-currency prepaid wallet per reseller, sales debit, commission entries and failed-provisioning refunds.
- Accounting summary, payment list and combined financial ledger grouped by currency, plus plan and reseller performance reports.
- Sale-time snapshots preserve the purchased plan name, profile, duration and currency even if the catalog is edited later.

## Deployment

1. Copy `.env.example` to `.env`.
2. Set unique random values for `POSTGRES_PASSWORD`, `CRM_JWT_SECRET`, `CRM_BOOTSTRAP_ADMIN_PASSWORD`, and `CRM_ROUTER_ENCRYPTION_KEY`.
3. Set `CRM_ROUTER_ALLOWED_CIDRS` to only the router management subnets that the backend is permitted to reach. Do not use `0.0.0.0/0`.
4. Ensure the router has HTTPS enabled with a trusted certificate and a dedicated RouterOS API user with only the required API/read/write policies. Do not use the full-privilege admin account.
5. Run `docker compose up -d --build`. The frontend binds to `127.0.0.1:8080`; publish it through the aaPanel reverse proxy with HTTPS.
6. Create the first admin account using the bootstrap username/password. After first login, change the password in Settings → Account Security, then clear the bootstrap environment values once the admin account exists. Password changes, role changes and account suspension revoke previously issued JWT sessions.

The router encryption key is essential. If it is lost, stored router passwords cannot be decrypted. Back it up securely, separately from the database backup.

## RouterOS notes

- The router must be RouterOS 7 with the User Manager package installed. In RouterOS, enable User Manager and profile mode (`/user-manager set enabled=yes use-profiles=yes`) before creating CRM plans or provisioning sales. MikroCRM checks these settings and refuses provisioning if they are off.
- Configure the router's NAS/RADIUS client and the relevant service-specific RADIUS settings separately. Enable RADIUS accounting and interim updates if you need session statistics and automatic enforcement/disconnection when usage limits are reached. MikroCRM does not silently rewrite the router's RADIUS/NAS configuration.
- The API user must be allowed to read/write the User Manager resources used by the app. Use a dedicated account with the minimum required policies.
- User Manager profile validity and limitation properties are configured on the router. A CRM plan references an existing profile; it does not invent or silently change the router's RADIUS settings.
- A sale provisions a profile assignment only after the recorded customer payment reaches the plan price. A reseller sale additionally requires sufficient reseller wallet credit.
- The CRM stores the RouterOS assignment identifier and reported end time where the router returns them. First-auth profiles may not have an end time until the first authentication. Session monitoring depends on accounting being enabled on the NAS.
- Test against a lab router before production. Never point the allowlist at arbitrary internet hosts.

## Deployment on aaPanel

After the release has been merged to `main` and that exact commit passed CI, substitute its full commit SHA and run from the server terminal:

```bash
cd /opt/mikrocrm
bash deploy/aaPanel-deploy.sh CI_VERIFIED_FULL_SHA
```

The script checks the remote commit and a clean Git tree, creates and checks a private PostgreSQL dump, fast-forwards `main`, rebuilds only the application images, and waits for `/api/ready`. If the rollout fails it attempts an application rollback and checks readiness. It never restores the database or removes volumes automatically. Backups default to `/opt/mikrocrm/backups`; verify restoration to a separate database before a schema-changing upgrade, and keep the router encryption key backed up separately.

## CI

GitHub Actions runs backend tests, PostgreSQL integration tests, frontend build and a Docker Compose startup/readiness test.

## Important operational limits

- No payment gateway is connected. Cash, POS, bank transfer and manual payments are recorded by staff.
- RouterOS provisioning is performed through HTTPS REST API. Hardware behavior, RADIUS/NAS settings, active session termination and certificate trust must be validated on the actual RouterOS 7.25.2 router before production use.
- Do not expose PostgreSQL or the backend port publicly. Only expose the frontend through a TLS reverse proxy.
- Back up PostgreSQL and the router encryption key before upgrades.

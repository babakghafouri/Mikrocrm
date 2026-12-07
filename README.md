# MikroCRM

Web CRM and billing for MikroTik RouterOS 7.25 / User Manager v7.

## Scope
Persian RTL and English UI; customers, service plans, sales, renewals, agents, internal wallet, manual payments, invoices, reporting, audit logs, multiple routers. No online payment gateway.

## Architecture
React + TypeScript frontend; FastAPI backend; PostgreSQL; Redis/Celery; Docker Compose; GitHub Actions.

## Integration
RouterOS REST over HTTPS with certificate verification, dedicated least-privilege account, encrypted credentials, explicit timeouts, reconciliation and idempotent provisioning. Never commit real router credentials. Verify User Manager endpoints on a test router before enabling writes.

## Delivery
1. Foundation and CI
2. Read-only router integration
3. Customer and plan management
4. Sales ledger and provisioning with reconciliation
5. Agent management and reporting
6. Security and deployment tests

Status: initial specification; not production-ready.

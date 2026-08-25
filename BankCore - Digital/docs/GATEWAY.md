# Phase 10 — FastAPI payment facade

**Simulation only.** FastAPI is a payment-facing door, not a bank.

## Who owns what

| Surface | Process | Examples |
|---------|---------|----------|
| Identity, KYC, accounts, beneficiaries, UPI-**ID** CRUD, transfers, withdrawals, statements, staff reverse/freeze/deposit, recon | Django `/api/v1` | `POST /transfers`, `POST /upi-ids` |
| UPI-style **protocol**: send, collect, QR, VPA resolve, refund, payment list | FastAPI `/gateway/v1` | `POST /payments`, `POST /collect` |

Unified money history is Django `GET /api/v1/transactions`. Payment-object status / collect inbox is the gateway.

## How Django and FastAPI communicate

They **do not** call each other over HTTP.

1. Both processes load the same codebase.
2. FastAPI lifespan calls `django.setup()` (`gateway/django_setup.py`).
3. JWT access tokens are issued by Django and verified with the same `services.tokens.decode_access`.
4. Payment routers call `services.payments` / `services.qr` / `services.upi`.
5. Those services call `TransactionEngine.execute` for any money movement.
6. MySQL is the system of record. Mongo is outbox-published after commit (Phase 9).

Rejected: a second SQLAlchemy ledger, FastAPI HTTP-calling Django for each pay, Redis, microservices.

## OpenAPI

Behind nginx: `http://localhost:8080/gateway/v1/docs` and `/gateway/v1/openapi.json`.

Money POSTs document the `Idempotency-Key` header. Auth is Bearer JWT (same 15-minute access token). Payloads include `"simulation": true`.

## Process rules (still binding)

- Sync `def` routes + `close_old_connections` around ORM (contract 2.4).
- CORS allowlist from `CORS_ALLOWED_ORIGINS`.
- Mongo failure does not fail readiness if MySQL is up.
- `X-BankCore-Simulation: true` and `X-Correlation-ID` on responses.

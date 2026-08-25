# BankCore — Architecture Contract (frozen)

**Version:** 1.0  
**Frozen on:** 2026-08-23 (Phase 1)  
**Binding documents:** this file + [`ARCHITECTURE_V2.md`](ARCHITECTURE_V2.md)  
**Non-binding for implementation details:** [`DESIGN.md`](DESIGN.md) product sections remain the requirements source; where they conflict with this contract, **this contract wins**.

This contract must not be changed casually during implementation. Allowed change procedure is at the bottom. Violating a MUST/MUST NOT is a defect, not a style issue.

---

## 0. Simulation

1. The system MUST be labeled a simulation in README, API payloads that represent a payment protocol (`"simulation": true`), and UI chrome.
2. The system MUST NOT connect to NPCI, real banks, real UPI handles, card networks, or real-money rails.
3. Resume/docs MUST NOT claim production banking compliance.

---

## 1. Shape

| # | Rule |
|---|------|
| 1.1 | BankCore is a **modular monolith**: one codebase, one MySQL financial store. |
| 1.2 | MUST run **two HTTP processes** from **one image**: Django/DRF (`web`) and FastAPI (`gateway`), plus a **worker**, MySQL, MongoDB, and **nginx**. |
| 1.3 | MUST NOT introduce microservices, a message bus, Redis, SQLAlchemy models, or a second ledger “to use FastAPI.” |
| 1.4 | `web` and `gateway` MUST NOT call each other over HTTP for money or authz. |
| 1.5 | Browser traffic MUST use the nginx origin (`/api/`, `/gateway/`, static UI). Tests MAY hit processes directly. |

---

## 2. Layering and dependencies

```
gateway  → services → apps.models
web      → services → apps.models
services → domain
domain   ↛ Django, DRF, FastAPI, PyMongo
models   ↛ gateway, DRF views
```

| # | Rule |
|---|------|
| 2.1 | `bankcore.domain` MUST remain framework-free. |
| 2.2 | Views/routers MUST be thin: authenticate, authorize, validate, call a service, map errors. |
| 2.3 | FastAPI MUST NOT declare SQLAlchemy (or equivalent) models. |
| 2.4 | FastAPI routes that use Django ORM MUST be sync `def`, and MUST call `close_old_connections` around the request. |
| 2.5 | Shared error envelope, pagination helpers, JWT verification, and health probes MUST live in shared modules, not copied. |

---

## 3. Money writer

| # | Rule |
|---|------|
| 3.1 | The **only** component allowed to `UPDATE accounts.balance` or `INSERT ledger_entries` is `TransactionEngine.execute`. |
| 3.2 | MUST NOT expose `balance` or `available_balance` as writable serializer/schema fields. |
| 3.3 | MUST NOT register financial models in Django Admin. |
| 3.4 | MUST NOT use `float`/`FLOAT`/`DOUBLE` for money. Python `decimal.Decimal` + MySQL `DECIMAL(15,2)`. JSON amounts are strings. Currency v1 is `INR` only. |
| 3.5 | Customer (`is_system=0`) balance MUST remain `>= 0`. |
| 3.6 | Every `POSTED` transaction MUST insert at least one DEBIT and one CREDIT whose amounts sum to equality, in the **same** SQL transaction as the balance updates. |
| 3.7 | Ledger rows MUST be insert-only. No UPDATE/DELETE in application code. No customer or admin API to edit ledger history. |
| 3.8 | Reconciliation MAY detect mismatches. It MUST NOT silently rewrite balances or ledger lines. |
| 3.9 | MongoDB MUST NOT store balances, ledger lines, or payment status used as authority. |

---

## 4. Wallet posting convention

For every account (customer or system):

- `CREDIT` increases `accounts.balance`
- `DEBIT` decreases `accounts.balance`

| Type | Debit | Credit |
|------|-------|--------|
| DEPOSIT | EXTERNAL_FUNDING | customer |
| WITHDRAWAL | customer | EXTERNAL_FUNDING |
| TRANSFER, UPI_PAY, UPI_COLLECT_FULFILL | payer | payee |
| REFUND, REVERSAL | original payee | original payer |

There is exactly one system account in v1: `EXTERNAL_FUNDING` (`is_system=1`, never returned to customer list APIs).

This is **wallet-direction** double-entry, not a full bank chart of accounts.

---

## 5. Engine pipeline

All money commands MUST follow this order:

1. Authentication  
2. Authorization (permission **and** object ownership)  
3. Schema / amount (`> 0`) / currency (`INR`)  
4. Resolve accounts (including VPA/QR)  
5. Command-specific rules (beneficiary, self-pay, freeze, customer status)  
6. `BEGIN`  
7. Idempotency insert (see §7)  
8. `SELECT FOR UPDATE` on all involved accounts **ordered by primary key ascending**  
9. Re-read status and balances  
10. Authoritative daily-limit check (SUM of today’s POSTED debits for the source account)  
11. Apply balances; insert `transactions` (`status=POSTED`) + type detail row + ledger pair (`balance_after` set)  
12. Payment CAS if applicable  
13. Inbox `notifications` + `event_outbox`  
14. `COMMIT`  
15. Return the response that was stored on the idempotency row  

On failure: rollback; no Mongo write from this request; structured error.

Unlocked prechecks MAY exist for fast-fail but MUST NOT replace steps 8–10.

---

## 6. Status vocabularies (do not mix)

### 6.1 `transactions.status`

v1 stored value: **`POSTED` only**.  
Failed attempts MUST NOT insert a transaction row.

### 6.2 `accounts.status`

`ACTIVE` | `FROZEN` | `CLOSED`  
Created `ACTIVE`. Close only if `balance == 0`.  
Frozen: debits rejected (`ACCOUNT_FROZEN`); credits allowed.  
Closed: no posts.

### 6.3 `customers.status`

`ACTIVE` | `SUSPENDED` | `CLOSED`  
`SUSPENDED`: login/read allowed; money commands fail `CUSTOMER_SUSPENDED`.

### 6.4 `kyc_records.status`

`PENDING` | `SUBMITTED` | `VERIFIED` | `REJECTED`  
Account create requires `VERIFIED`.

### 6.5 `payments.status`

Persisted in v1: `INITIATED` | `SUCCESS` | `FAILED` | `EXPIRED` | `REFUND_REQUESTED` | `REFUNDED` | `REVERSED`

| From | To | When |
|------|----|------|
| INITIATED | SUCCESS | collect accept posts money |
| INITIATED | FAILED | collect reject, or send not persisted (send fails with API error and **no row**) |
| INITIATED | EXPIRED | worker, `expires_at` passed |
| SUCCESS | REFUNDED | clawback posted |
| SUCCESS | REFUND_REQUESTED | clawback not possible (payee funds) |
| REFUND_REQUESTED | REFUNDED | later clawback posted |
| REFUND_REQUESTED | SUCCESS | request cancelled by staff |
| SUCCESS | REVERSED | staff reversal posted |

MUST NOT persist `PROCESSING` in v1.  
Transitions MUST use CAS (`WHERE status=expected`). Illegal transition → `409 INVALID_STATE_TRANSITION`.

Send/QR: insert payment as `SUCCESS` in the same SQL tx as the POSTED transaction. No INITIATED row for a completed send.

---

## 7. Idempotency

| # | Rule |
|---|------|
| 7.1 | Required header `Idempotency-Key` on money POSTs listed in §12. |
| 7.2 | Uniqueness: `(actor_user_id, key)`. |
| 7.3 | Store SHA-256 of the canonical request body. Same key, different hash → `409 IDEMPOTENCY_CONFLICT`. |
| 7.4 | Same key, same hash → replay stored HTTP status + body. |
| 7.5 | Insert of the key MUST be inside the money SQL transaction. |
| 7.6 | Not required on freeze, KYC, beneficiary, profile, or GET. |

---

## 8. Concurrency and identity uniqueness

| Entity | Unique |
|--------|--------|
| `users.email` | forever (deactivation does not free it) |
| `users.phone` | where not null |
| `accounts.account_number` | global, never reused |
| `upi_ids` normalized handle | global, case-insensitive |
| `transactions.reference` | global |
| `idempotency_keys (actor_user_id, key)` | composite |
| refresh `jti` | global |

Locks: involved account rows, sorted by PK.  
Self-pay: forbidden for UPI send/collect/QR (`SELF_PAYMENT_FORBIDDEN`). Allowed for `TRANSFER` between two accounts of the same customer.

---

## 9. Data stores

### 9.1 MySQL (authority)

Users, RBAC, tokens, login_attempts, customers, kyc, accounts, beneficiaries, upi_ids, transaction_limits, transactions, deposits, withdrawals, transfers, payments, payment_requests, payment_reversals, ledger_entries, notifications (inbox), idempotency_keys, event_outbox, risk_reviews, reconciliation_runs, Django cache table.

`deposits` / `withdrawals` / `transfers` / `payment_reversals` are **1:1 detail** of `transactions`, written only by the engine.

### 9.2 MongoDB (derived events)

`activity_logs`, `security_events`, `api_logs`, `fraud_events`, `notification_events`.

Each document MUST include: `event_id`, `event_type`, `timestamp`, `correlation_id`, `severity`, `metadata`. `user_id` when applicable.

MUST NOT log passwords, raw JWTs, refresh tokens, secrets, or full government IDs.

TTL: `api_logs` 7 days; others 30 days (configurable env). Indexes: `event_id` unique, `(timestamp)`, `(user_id, timestamp)`, `(correlation_id)`, `(event_type, timestamp)`.

### 9.3 Outbox

Mongo writes happen **only** via worker consumption of `event_outbox`. At-least-once; publisher idempotent on `event_id`. Money HTTP success MUST NOT depend on Mongo being up (outbox stays unpublished).

### 9.4 Risk

Rule engine MUST NOT block, reverse, or freeze automatically.  
`risk_reviews` (MySQL) is the admin workflow. `fraud_events` (Mongo) is the log.

---

## 10. Security

| # | Rule |
|---|------|
| 10.1 | Passwords: Argon2id (Django hasher). |
| 10.2 | Access JWT 15 min; claims `sub, jti, iat, exp, typ=access` only. Perms loaded from DB. |
| 10.3 | Refresh 7 days; hashed `jti` stored; rotation; reuse of a family id revokes the family. |
| 10.4 | APIs: Bearer only. MUST NOT use cookie session for `/api` or `/gateway`. Django Admin (if enabled) uses CSRF. |
| 10.5 | Object-level: a customer MUST only read/mutate own resources. Staff endpoints under `/api/v1/staff/`. |
| 10.6 | Register/update schemas MUST NOT accept `role`, `is_staff`, `is_superuser`, `balance`. |
| 10.7 | VPA resolve: authenticated, masked name only, rate-limited, no account number. |
| 10.8 | QR payload: HMAC + expiry; verified server-side. |
| 10.9 | Rate limits: login_attempts as lockout source of truth; DatabaseCache for ceilings (register/login/money). No Redis in v1. |
| 10.10 | Secrets only from environment. `.env` gitignored. |
| 10.11 | No MPIN in v1. No email-verification gate in v1. |
| 10.12 | CORS allowlist from env (nginx origin). |

Stop-switches: see Architecture V2 CHG-07 (auth lock vs customer suspended vs account frozen).

---

## 11. API ownership

### Django `/api/v1`

Auth, me, KYC, accounts (create/list/get/statement), staff freeze/unfreeze/deposit, beneficiaries, UPI-ID management, transfers, withdrawals, unified **transactions** history, notification inbox, staff risk reviews, staff reports.

### FastAPI `/gateway/v1`

Health, payments send/list/get, collect create/accept/reject, QR generate, VPA resolve, payment refund.

Nginx: `/api/` → web, `/gateway/` → gateway.

Versioning: URL prefix `/v1`. Breaking changes require `/v2` (not in this project unless contracted).

Pagination: `limit` (default 20, max 100) + `offset`.

Datetimes: UTC ISO-8601.

---

## 12. Money POST surface (idempotent)

| Method | Path | Command |
|--------|------|---------|
| POST | `/api/v1/staff/accounts/{id}/deposit` | DEPOSIT |
| POST | `/api/v1/withdrawals` | WITHDRAWAL |
| POST | `/api/v1/transfers` | TRANSFER |
| POST | `/gateway/v1/payments` | UPI_PAY (VPA or QR) |
| POST | `/gateway/v1/collect` | collect intent (no ledger if INITIATED) |
| POST | `/gateway/v1/collect/{id}/accept` | UPI_COLLECT_FULFILL |
| POST | `/gateway/v1/payments/{id}/refund` | REFUND |
| POST | `/api/v1/staff/payments/{id}/reverse` | REVERSAL |

---

## 13. Authorization matrix (money and freeze)

| Operation | Customer | Employee | Admin |
|-----------|----------|----------|-------|
| Deposit | No | Yes | Yes |
| Withdraw / transfer / UPI send / collect | Own | No | No |
| Refund own successful outbound payment | Yes | Yes | Yes |
| Reversal | No | Yes | Yes |
| Freeze / unfreeze | No | Yes | Yes |
| Manage roles | No | No | Yes |
| Edit ledger | Never | Never | Never |

Permissions are assigned to roles and checked **with** ownership. Role name alone is insufficient.

Frozen permission codes (v1):

```
identity.user.read
identity.role.manage
customers.profile.read_own
customers.profile.read_any
customers.kyc.submit
customers.kyc.review
banking.account.read_own
banking.account.read_any
banking.account.open
banking.account.freeze
banking.account.fund
banking.account.close
payments.send
payments.collect
payments.refund
payments.reverse
ledger.read_own
ledger.read_any
risk.review
reports.read
notifications.read_own
```

---

## 14. Derived `available_balance`

Not a column. API MAY return:

```
available_balance = 0 if account.FROZEN or customer.SUSPENDED or customer.CLOSED else account.balance
```

---

## 15. HTTP errors (selected)

Use the envelope in V2 §2.10.

| Code | HTTP |
|------|------|
| `INSUFFICIENT_BALANCE` | 422 |
| `ACCOUNT_FROZEN` | 409 |
| `ACCOUNT_INVALID` | 409 |
| `CUSTOMER_SUSPENDED` | 403 |
| `VPA_NOT_FOUND` | 404 |
| `SELF_PAYMENT_FORBIDDEN` | 409 |
| `IDEMPOTENCY_CONFLICT` | 409 |
| `IDEMPOTENCY_KEY_REQUIRED` | 400 |
| `LIMIT_EXCEEDED` | 409 |
| `INVALID_STATE_TRANSITION` | 409 |
| `FORBIDDEN` | 403 |
| `NOT_FOUND` | 404 |
| `VALIDATION_ERROR` | 400 |
| `INTERNAL_ERROR` | 500 |

`correlation_id` on every error. Prefer 409 for state conflicts, 403 for authz, 422 for insufficient funds.

---

## 16. Observability

- Structured logs: JSON or key=value; include `correlation_id`.
- Accept `X-Correlation-ID` or generate a UUID.
- Health: liveness (process up) vs readiness (MySQL ping). Gateway readiness uses Django DB connection. Mongo failure MUST NOT make money APIs unready; MAY degrade `/health/ready` with a non-critical flag.
- Worker heartbeat logged; unpublished outbox age is a metric/log.

---

## 17. Testing gates (cannot skip)

The following MUST exist before Phase 6 is considered complete:

1. Concurrent withdrawals that would overdraw: only one POSTED; balances + ledger match.  
2. Idempotent replay returns the same body; conflicting body 409.  
3. Frozen source debit fails; no ledger.  
4. Engine exception mid-flight rolls back balance and ledger.  
5. Customer cannot GET/POST another customer’s account (IDOR).  
6. Customer cannot call staff deposit or freeze.  
7. Register cannot set `is_staff` / role.  
8. Ledger I1 and I2 hold after deposit+transfer+withdraw.  

Later phases add payment-state, expiry, refund-without-negative, and recon tests. Phase 10 MUST include a test that gateway pay and Django transfer both go through `TransactionEngine.execute` (single writer).

---

## 18. Folder contract (Phase 3+)

```
docs/                 DESIGN, review, V2, this contract, later schema
bankcore/domain/
bankcore/services/    includes transaction_engine.py
bankcore/apps/
bankcore/config/
gateway/              FastAPI only
frontend/
tests/
infra/                nginx, mysql init
```

Python package names MUST NOT create an `accounts` vs `django.contrib.auth` clash: banking accounts live in `apps.banking`.

---

## 19. Change control

You MAY:

- Add columns that do not break uniqueness or money rules (Phase 2 detail).
- Add permission codes with a contract amendment.
- Add indexes, tests, UI, and documentation.

You MUST NOT, without an explicit “Contract Amendment” section signed off in chat:

- Add a second money writer or HTTP Django↔FastAPI money path.
- Put financial authority in MongoDB.
- Persist `PROCESSING` or add Redis/SQLAlchemy/microservices.
- Expose balance PATCH / Django Admin editing of money.
- Allow negative customer balances.
- Mix `transactions.status` with `payments.status` in one column.
- Skip concurrent tests on the engine.

If a later phase prompt conflicts with this contract, **stop and surface the conflict** before coding.

---

## 20. Contract summary (print this on the wall)

1. One engine. One ledger. One MySQL.  
2. FastAPI is a payment facade, not a bank.  
3. Mongo is a diary, not a cashier.  
4. No float. No balance CRUD. No negative customers.  
5. Locks in id order. Idempotency inside the transaction.  
6. Wallet-direction double-entry in the same COMMIT.  
7. Nginx is the browser door.  
8. When in doubt, refuse the feature.

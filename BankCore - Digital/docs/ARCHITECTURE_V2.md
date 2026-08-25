# BankCore — Architecture V2

**Status:** Accepted as the implementation baseline pending the frozen contract.  
**Supersedes:** `DESIGN.md` sections 7–14 and the open questions in that file.  
**Does not supersede:** PRD, functional/non-functional requirements, roles, journeys, and feature list, except where a change below explicitly alters product behavior.  
**Code:** none.

---

## 1. Change log

Every material change from v0.1. Format required by Phase 1.

---

### CHG-01 — FastAPI is sync-on-ORM, not async-on-Django

**OLD DECISION:** FastAPI process calls `django.setup()` and uses the shared engine; async vs sync unspecified.  
**NEW DECISION:** All FastAPI routes that touch MySQL/Django ORM are **plain `def`** (Starlette threadpool), not `async def`. Django is set up once in the FastAPI lifespan. DB connections are closed at request end (`close_old_connections`). Async Mongo clients are **not** used on these request paths. The worker may use sync PyMongo.  
**REASON:** Django ORM inside `async def` blocks the event loop (review P2, F1). A threadpool sync route is the honest way to share ORM without SQLAlchemy.  
**TRADE-OFF:** We do not demonstrate FastAPI’s async I/O on the money path. That is acceptable: money is lock-bound, not I/O-concurrency-bound. Health endpoints may be `async def` if they do not use the ORM unsafely.

---

### CHG-02 — One image, two HTTP processes, one nginx origin

**OLD DECISION:** `web` + `gateway` + later nginx; browser might call two ports.  
**NEW DECISION:** One Docker **image**. Two run commands: `web` (Gunicorn Django) and `gateway` (Uvicorn FastAPI). **Nginx is in Compose from Phase 3** and is the only browser origin: `/api/` → web, `/gateway/` → gateway, `/` → frontend. CORS allowlist is that origin. Processes do **not** call each other over HTTP.  
**REASON:** Review A1. Two ports in local dev create dual CORS and dual cookie mistakes. Phase 15 already wants a reverse proxy.  
**TRADE-OFF:** Compose is one service heavier from day one. Worth it. Direct port access remains for curl/tests.

---

### CHG-03 — Ledger posting is an engine private function

**OLD DECISION:** `LedgerService` sits beside `TransactionEngine`.  
**NEW DECISION:** Only `TransactionEngine.execute()` may insert `ledger_entries` or update `accounts.balance`. Ledger helpers are private to the engine module (or a submodule imported **only** by the engine). Reconciliation is read-only.  
**REASON:** Review D1. A public `LedgerService.post()` is a second money writer.  
**TRADE-OFF:** Slightly less “service-looking” UML. Stronger invariant.

---

### CHG-04 — Wallet-direction double-entry; one system account

**OLD DECISION:** CASH / EXTERNAL_FUNDING / CLEARING / SUSPENSE; CoA not named.  
**NEW DECISION:** **Wallet convention:** for any account, `CREDIT` increases that account’s `balance`, `DEBIT` decreases it. Customer-visible balance = `sum(CREDIT) − sum(DEBIT)`. One seeded system account `EXTERNAL_FUNDING` (`is_system=True`, `customer_id=NULL`). Deposit = Dr EXTERNAL_FUNDING + Cr customer. Withdrawal = reverse. Transfer/UPI = Dr payer + Cr payee. No CLEARING, no SUSPENSE, no IFRS asset/liability normals in v1.  
**REASON:** Review C1 and the CoA/wallet mix. Interviews can still explain true bank liability accounting as a *future* improvement.  
**TRADE-OFF:** Not textbook bank accounting. Explicitly documented so we do not pretend it is.

---

### CHG-05 — Drop `available_balance` column

**OLD DECISION:** Cached `balance` and `available_balance`; freeze sets available to 0.  
**NEW DECISION:** One cached column: `accounts.balance`. API field `available_balance` is **derived**: `0` if status is `FROZEN` or customer is `SUSPENDED` or user is locked for transactions; else `balance`. Holds are out of scope.  
**REASON:** Review X2, B2. Two cached money columns without holds is a consistency bug factory.  
**TRADE-OFF:** Adding authorization holds later requires a migration. Deferred on purpose.

---

### CHG-06 — Account statuses: ACTIVE | FROZEN | CLOSED

**OLD DECISION:** PENDING, ACTIVE, FROZEN, CLOSED. Account opening already requires verified KYC.  
**NEW DECISION:** New accounts are created `ACTIVE`. No `PENDING` account.  
**REASON:** PENDING duplicated KYC.  
**TRADE-OFF:** Cannot “pre-open” an account before KYC. Product already forbids that.

---

### CHG-07 — Three stop-switches, explicit precedence

**OLD DECISION:** User lock, customer SUSPENDED, account FROZEN, overlapping.  
**NEW DECISION:**

| Switch | Meaning | Effect |
|--------|---------|--------|
| User auth lockout | Too many failed logins | Cannot obtain new tokens until `locked_until` |
| Customer `SUSPENDED` | Ops block | Can log in and read; **all** money commands fail `CUSTOMER_SUSPENDED` |
| Account `FROZEN` | Ops block on one account | Debits fail `ACCOUNT_FROZEN`; credits allowed |

Closed customer or closed account: no debits, no credits.  
**REASON:** Review S8.  
**TRADE-OFF:** More states to test; fewer “why did this 403?” surprises.

---

### CHG-08 — Email unique forever; no MPIN; no email-verify gate

**OLD DECISION:** Soft-delete users; unique email unspecified; email verify in the journey; MPIN in the pay sequence.  
**NEW DECISION:** `users.email` unique (active or deactivated). Deactivation does not free the email. v1 **has no** email-verification gate and **no** MPIN/UPI PIN. Auth is password + JWT.  
**REASON:** Review B1, X7, S5. Partial unique indexes + fake 2FA are cost without educational value.  
**TRADE-OFF:** Less “real UPI” theater. Honest. Password-reset remains P1 and log-only.

---

### CHG-09 — Idempotency is inside the SQL transaction

**OLD DECISION:** Reserve key, then BEGIN.  
**NEW DECISION:** `BEGIN` → insert `idempotency_keys(actor_user_id, key, request_hash)` → on duplicate: `ROLLBACK` to a savepoint / catch IntegrityError → return stored `response_code` + `response_body` if hash matches, else **409 `IDEMPOTENCY_CONFLICT`**. Money, ledger, payment status, outbox, inbox rows share this transaction. Stored response is written **before COMMIT**. Concurrent duplicates: one insert wins; the loser waits until it can read the winner’s row (short retry).  
**REASON:** Review X3, S7, T4.  
**TRADE-OFF:** Slightly longer transactions. Correctness over micro-optimization.

Scope: **money POST only** (deposit, withdraw, transfer, payment send, collect create, collect accept, refund, reversal). Not freeze/KYC/beneficiary.

---

### CHG-10 — Engine statuses vs payment statuses are different types

**OLD DECISION:** Mixed SUCCESS/POSTED/PROCESSING on “transaction.”  
**NEW DECISION:**

- **`transactions.status`:** `POSTED` only in v1. Rows that do not post are **not inserted**. Validation failures are API errors, not tx rows.
- **`payments.status`:** see CHG-11.
- Never store engine `FAILED` / `REJECTED` rows.

**REASON:** Review X1, T2. A posted transaction is immutable history. A failed attempt is an error + security/activity event.  
**TRADE-OFF:** You cannot SQL-query “all failed transfers” from `transactions`. Use Mongo `activity_logs` / API logs and tests. Preferable to a table of half-rows.

---

### CHG-11 — Payment state machine for a synchronous engine

**OLD DECISION:** Persist INITIATED, PROCESSING, EXPIRED from PROCESSING, REFUND_REQUESTED always.  
**NEW DECISION:**

**Send / QR pay (sync):** one HTTP request, one SQL transaction. Insert `payments` as `SUCCESS` together with the `POSTED` transaction. Do **not** persist `PROCESSING`. If validation fails, no payment row.

**Collect:** `POST collect` inserts `payments` (+ request detail) as `INITIATED` (no ledger). Expiry worker: `INITIATED → EXPIRED` if `expires_at < now` (CAS). Accept: `INITIATED → SUCCESS` in the same SQL tx as posting. Reject: `INITIATED → FAILED`. Invalid: no transition.

**Refund:** `POST refund` attempts clawback in one SQL tx. If payee `balance >= amount` and status CAS `SUCCESS → REFUNDED`, post reverse legs (new `POSTED` tx). If payee lacks funds, CAS `SUCCESS → REFUND_REQUESTED` (no money) and create a staff `risk_reviews`/`refund_queue` item — actually keep it on the payment row; staff retry. **No negative balances.**

**Reversal:** employee/admin only; same fund rule as refund; `SUCCESS → REVERSED` (not from `REFUNDED`). Cannot reverse a refunded payment; cannot refund a reversed payment.

**REASON:** Review X8, C4, T2, T3. Matches the master prompt’s states without unreachable crash states.  
**TRADE-OFF:** `PROCESSING` exists in the **allowed enum** for documentation/future async PSP, but v1 writers must not set it. Tests assert no `PROCESSING` rows.

---

### CHG-12 — No negative customer balances

**OLD DECISION:** Implied by insufficient-funds checks; not stated for refunds.  
**NEW DECISION:** Customer (`is_system=0`) `balance` must remain `>= 0`. Engine rejects otherwise. `EXTERNAL_FUNDING` **may** go arbitrarily negative (it is the counterpart, not customer money).  
**REASON:** Review T3.  
**TRADE-OFF:** Some refunds stuck in `REFUND_REQUESTED` until the payee receives funds. Correct.

---

### CHG-13 — Limit check after lock; no usage counter table in v1

**OLD DECISION:** Limit validation in the pipeline before BEGIN; optional `daily_limit_usage`.  
**NEW DECISION:** Optional unlocked precheck. Authoritative daily debit total = `SUM(transactions.amount)` for that account, `POSTED`, debit-side types, `posted_at` in current UTC day, computed **after** account locks. Index `(account_id, posted_at)`. No `daily_limit_usage` table.  
**REASON:** Review X4, T4, P3.  
**TRADE-OFF:** Extra SUM per transfer. Fine at v1 scale.

---

### CHG-14 — Detail tables, not second writers

**OLD DECISION:** `deposits`, `withdrawals`, `transfers`, `payment_reversals` listed without a write rule.  
**NEW DECISION:** `transactions` is the **header** (always). Type-specific tables are **1:1 detail**, inserted only by the engine in the same SQL tx. Nothing in those tables is a balance authority. `payment_reversals` is the detail for `type=REVERSAL`. Payments own UPI-specific fields.  
**REASON:** Honors the Phase 2 table list (review C6) without three ledgers.  
**TRADE-OFF:** More tables than a single wide row. Clearer constraints (e.g. deposit has no source customer account).

---

### CHG-15 — Unified history vs payment protocol API

**OLD DECISION:** Two GET lists, no owner.  
**NEW DECISION:**

| Need | API | Process |
|------|-----|---------|
| All money movement (deposit, withdraw, transfer, UPI, refund) | `GET /api/v1/transactions` | Django |
| UPI-style payment objects + collect inbox | `GET /gateway/v1/payments` | FastAPI |
| Account statement | `GET /api/v1/accounts/{id}/statement` | Django (ledger lines) |

Customer dashboard **history tab** uses Django transactions. Payment status / collect uses gateway.  
**REASON:** Review A2, A3, D2.  
**TRADE-OFF:** Frontend must know two prefixes (still one origin).

---

### CHG-16 — QR is stateless; one pay endpoint

**OLD DECISION:** `QrPayload` table; `POST /qr` and `POST /qr/pay`.  
**NEW DECISION:** `POST /gateway/v1/qr` returns an HMAC-signed payload + PNG (not stored). `POST /gateway/v1/payments` accepts either VPAs **or** a `qr_payload` field. No `/qr/pay`. Invalid/expired signature → 400.  
**REASON:** Review C2, A4.  
**TRADE-OFF:** Cannot “list issued QRs.” Not needed.

---

### CHG-17 — Django Admin must not touch money

**OLD DECISION:** `/admin/` for superuser, “not for money edits.”  
**NEW DECISION:** Financial models (`Account`, `Transaction`, detail tables, `LedgerEntry`, `Payment*`, `IdempotencyKey`) are **not registered** in Django Admin. Admin may be used in development for `User`/`Role` only, or omitted. Staff money ops go through `/api/v1/staff/...` which call the engine.  
**REASON:** Review S1.  
**TRADE-OFF:** Less click-ops. Safer.

---

### CHG-18 — VPA resolve is authenticated and rate-limited

**OLD DECISION:** Limited public payee name.  
**NEW DECISION:** `GET /gateway/v1/vpa/{vpa}` requires a valid access token. Returns `{ vpa, display_name_masked, simulation: true }` only — no account number, no balance, no customer id. Rate-limited. Missing VPA → same 404 as malformed (no oracle).  
**REASON:** Review S2.  
**TRADE-OFF:** Slightly worse UX for “check name before pay.” Safer.

---

### CHG-19 — JWT: subject only; perms loaded server-side

**OLD DECISION:** Claims may include role and perms; v1 prefers DB.  
**NEW DECISION:** Access token claims: `sub` (user id), `jti`, `iat`, `exp`, `typ=access`. Refresh: `typ=refresh`, `jti`, `fam` (family id). Roles/permissions loaded from MySQL each request (cache OK for the request). Revoke: delete/rotate refresh family; access dies at expiry (15 min).  
**REASON:** Review S6, S4.  
**TRADE-OFF:** Extra DB read per request. Simple cache in-process is enough for v1.

---

### CHG-20 — Rate limits without Redis

**OLD DECISION:** “Rate limiting strategy” unnamed.  
**NEW DECISION:** Login brute force = `login_attempts` in MySQL (source of truth). Additional ceilings use **Django cache with DatabaseCache** (MySQL), shared by web and gateway (gateway uses the same cache table via Django). Limits: register 5/hour/IP; login 10/15min/IP plus lockout after 5 failures/user; money POST 30/min/user.  
**REASON:** Review S3. Redis is not in the prompt stack.  
**TRADE-OFF:** Cache table writes under load. Fine for portfolio traffic.

---

### CHG-21 — Outbox is mandatory; Mongo never authorizes

**OLD DECISION:** Outbox mentioned; diagram showed EventLogger writing Mongo beside the engine.  
**NEW DECISION:** Money SQL tx inserts `event_outbox` rows. Worker publishes to Mongo and marks published. Customer inbox `notifications` rows are inserted in the **same money SQL tx** (user-visible, ACID). Mongo `notification_events` are the async copy for ops. Lockout, idempotency, balances, payment CAS **never** read Mongo.  
**REASON:** Review T1, T5, M1, M4, D3.  
**TRADE-OFF:** Worker is required from the first money phase (can run as `manage.py process_outbox` in the same compose service until Phase 9).

---

### CHG-22 — Risk: MySQL owns the queue, Mongo owns the event

**OLD DECISION:** Both stores mentioned.  
**NEW DECISION:** Rule engine (pure functions) runs **after** commit in the worker (or in-process after commit for v1 simplicity, but must not fail the HTTP money response). It inserts `risk_reviews` (MySQL: status, score, reason, rule_id, transaction_id) and an outbox event → `fraud_events`. Admins mutate **only** `risk_reviews`. Rules **never auto-block** and **never reverse money**.  
**REASON:** Review M2 and the master prompt (“do not automatically block”).  
**TRADE-OFF:** Risk is near-real-time, not atomic with posting. Correct: risk must not roll back a committed transfer.

---

### CHG-23 — Shared HTTP kit; domain package

**OLD DECISION:** Layering existed; `services` mixed with apps; errors duplicated.  
**NEW DECISION:**

```
bankcore/domain/     # no Django: Money, PaymentState, errors, commands
bankcore/services/   # Django ORM use-cases; engine
bankcore/apps/       # models, DRF views
gateway/             # FastAPI routers/schemas only
```

`domain` must not import Django, DRF, FastAPI, or PyMongo.  
One error envelope helper used by DRF exception handler **and** FastAPI exception handlers.  
**REASON:** Review D4, F2.  
**TRADE-OFF:** One extra package. Prevents “Pydantic domain” drift.

---

### CHG-24 — Pagination, money JSON, password hasher

**OLD DECISION:** Cursor or offset; Argon2 “if available.”  
**NEW DECISION:** Limit/offset (`limit` default 20, max 100, `offset`). Money in JSON is **string** `"250.00"`. Hasher: **Argon2id** via `django[argon2]` as the default password hasher (PBKDF2 remains in `PASSWORD_HASHERS` for any future fallback).  
**REASON:** Review X10. Argon2 is one extra extra that Django supports cleanly.  
**TRADE-OFF:** Offset pagination degrades on deep pages. Admin dashboards will not be that deep in v1.

---

### CHG-25 — No `reports` app; no unused tables in v1 logical model

**OLD DECISION:** `reports` app; `QrPayload` model.  
**NEW DECISION:** Reports are staff views/queries on `transactions`. Drop `QrPayload`. Keep `risk` as an app because `risk_reviews` is a real table.  
**REASON:** Review C3, C2.  
**TRADE-OFF:** Reports code lives next to staff APIs.

---

### CHG-26 — Connection budget and worker

**OLD DECISION:** Unspecified pools; worker “optional loop.”  
**NEW DECISION:** Compose: MySQL `max_connections` ≥ 100. Each of `web`, `gateway`, `worker` uses ≤ 10 ORM connections. Worker is a **required** process from Phase 6 onward: outbox, collect expiry. Recon is a cron/management command, not a tight loop.  
**REASON:** Review P1.  
**TRADE-OFF:** Three app containers. Matches Phase 15.

---

### CHG-27 — Ledger `balance_after` required; opening = 0

**OLD DECISION:** Optional snapshot; I2 mentions opening.  
**NEW DECISION:** Every ledger line stores `balance_after` of **that** account after the line (computed in engine while holding the row lock). New accounts open at `0`. I2: `accounts.balance == SUM(credit) − SUM(debit)` for that account.  
**REASON:** Review B3, T6.  
**TRADE-OFF:** Slightly more care in posting order (debit/credit sequence per account).

---

### CHG-28 — System accounts hidden; UUID PKs + human reference

**OLD DECISION:** System accounts vague; ULID vs UUID open.  
**NEW DECISION:** PKs are UUID (v4). `transactions.reference` is a unique public string `TXN` + Crockford ULID or equivalent sortable id. `accounts.account_number` is a unique 12-digit decimal with a check digit. `upi_ids.handle` unique case-insensitive `@bankcore`. Customer list endpoints **filter `is_system=0`**.  
**REASON:** Review B4, B6.  
**TRADE-OFF:** UUID PKs are larger than ints; fine.

---

### CHG-29 — Phase grouping frozen so FastAPI is not a second bank

**OLD DECISION:** Phases 3, 7, 10 all touch FastAPI; 6 vs 8 split ledger.  
**NEW DECISION:** See §3. Phase 6 **posts ledger**. Phase 8 **only** recon + immutability guards + invariant tests. Phase 3 FastAPI = health + error envelope + django.setup proof. Phase 7 implements UPI **services + Django-or-gateway routes against the engine**. Phase 10 **must not** add a second posting path; it completes gateway routers/OpenAPI/tests if any remain.  
**REASON:** Review F3.  
**TRADE-OFF:** Phase 10 may be thin. That is a success.

---

### CHG-30 — Who may refund / reverse / deposit

**OLD DECISION:** Ambiguous.  
**NEW DECISION:**

| Operation | Customer | Employee | Admin |
|-----------|----------|----------|-------|
| Deposit (engine `DEPOSIT`) | No | Yes | Yes |
| Withdraw / transfer | Own accounts | No | No |
| UPI send / collect / QR | Own | No | No |
| Refund request on own **successful outbound** payment | Yes | Yes | Yes |
| Reversal | No | Yes | Yes |
| Freeze | No | Yes | Yes |
| Role manage | No | No | Yes |

**REASON:** Review X5, X6.  
**TRADE-OFF:** Employees cannot “helpfully” transfer for a customer (reduces impersonation).

---

## 2. Architecture V2 (restated)

### 2.1 Processes

```mermaid
flowchart TB
  BROWSER[Browser]
  NGINX[Nginx single origin]
  WEB[web: Gunicorn Django DRF]
  GW[gateway: Uvicorn FastAPI sync routes]
  WRK[worker: outbox + expiry]
  MY[(MySQL system of record)]
  MO[(MongoDB events)]

  BROWSER --> NGINX
  NGINX -->|/api /admin /static /| WEB
  NGINX -->|/gateway| GW
  WEB --> MY
  GW --> MY
  WRK --> MY
  WRK --> MO
  WEB -.outbox write.-> MY
  GW -.outbox write.-> MY
```

No HTTP between web and gateway. Shared code, shared MySQL, shared JWT secret, shared cache table.

### 2.2 Layers

```
Routers / Views        (DRF, FastAPI)     authn/z, parse, map errors
Services               (Django ORM)       use-cases
TransactionEngine      (Django ORM)       the only money writer
domain                 (pure Python)      money, states, error codes
MySQL / outbox
Worker → Mongo
```

### 2.3 Django apps (V2)

`common`, `identity`, `customers`, `banking`, `transactions`, `payments`, `ledger`, `notifications`, `risk`

No `reports` app.

### 2.4 FastAPI owns (only)

- Health (and ready: ping MySQL via Django connection)
- UPI-style send (`POST /payments`)
- Payment get/list (protocol view)
- Collect create/accept/reject
- QR generate
- VPA resolve
- Payment refund

### 2.5 Django owns (only)

- Auth, users, roles, permissions
- Customer + KYC
- Accounts, freeze, close, staff deposit
- Beneficiaries, UPI-ID **management**
- Transfers, withdrawals
- Unified transaction history + statements
- Notification inbox read/unread
- Staff risk review, volume reports
- Admin (non-financial)

### 2.6 Engine pipeline (normative)

```
AuthN → AuthZ → schema/amount/currency
→ resolve accounts (VPA / number / QR)
→ self-pay rule (UPI/collect only)
→ BEGIN
→ idempotency insert
→ lock accounts by id ASC (include EXTERNAL_FUNDING if used)
→ re-read status + customer status
→ balance and daily-limit checks
→ update balances
→ insert transaction POSTED + detail row + ledger pair (balance_after set)
→ update payment row if any (CAS)
→ inbox notifications + event_outbox
→ COMMIT
→ return stored idempotent response
```

On any exception: rollback, no Mongo, API error.

### 2.7 Payment states (normative)

Allowed persisted states in v1:  
`INITIATED | SUCCESS | FAILED | EXPIRED | REFUND_REQUESTED | REFUNDED | REVERSED`

Allowed transitions:

```
INITIATED → SUCCESS | FAILED | EXPIRED
SUCCESS → REFUNDED | REFUND_REQUESTED | REVERSED
REFUND_REQUESTED → REFUNDED | SUCCESS   # SUCCESS = staff cancel request
```

`PROCESSING` is not written in v1.  
CAS: `UPDATE ... WHERE id=? AND status=expected`. 0 rows → 409 `INVALID_STATE_TRANSITION`.

### 2.8 Data placement (normative)

**MySQL:** users, roles, permissions, refresh tokens, login attempts, customers, KYC, accounts, beneficiaries, upi_ids, limits, transactions + details, payments, ledger, inbox notifications, idempotency, event_outbox, risk_reviews, cache table.

**MongoDB:** `activity_logs`, `security_events`, `api_logs`, `fraud_events`, `notification_events`.

**Forbidden in Mongo:** balances, ledger, payment status as authority, lockout counters.

### 2.9 Event outbox (normative)

Columns conceptually: `id`, `event_type`, `payload_json` (no secrets), `correlation_id`, `created_at`, `published_at`. Worker: poll unpublished, insert Mongo, set `published_at`. At-least-once: Mongo inserts must be idempotent on `event_id`.

### 2.10 Error envelope (normative)

```json
{
  "error": {
    "code": "INSUFFICIENT_BALANCE",
    "message": "Available balance is insufficient.",
    "details": {},
    "correlation_id": "uuid"
  }
}
```

Same shape on Django and FastAPI.

---

## 3. Implementation grouping (still phase-gated)

| Phase | Architecture V2 meaning |
|-------|-------------------------|
| 2 | DDL matching this document + contract |
| 3 | Image, compose (nginx+web+gateway+mysql+mongo), health, logging, errors, `django.setup` in gateway **with no banking** |
| 4 | Identity, JWT as specified, RBAC, lockout, IDOR tests |
| 5 | Customer, KYC, accounts (single `balance`), freeze |
| 6 | Engine + detail tables + ledger posting + concurrency tests |
| 7 | Payments domain + gateway routes using engine |
| 8 | Recon command, immutability, invariant tests (no new writer) |
| 9 | Worker hardening, Mongo indexes, TTL, redaction tests |
| 10 | Gateway OpenAPI polish only; **no new posting path** |
| 11+ | Unchanged intent from DESIGN.md |

---

## 4. Open questions — closed

| Question (v0.1) | V2 answer |
|-----------------|-----------|
| Shared ORM vs HTTP | Shared ORM, sync FastAPI routes |
| Argon2 vs PBKDF2 | Argon2id default |
| Collect by account or VPA | Both |
| Credits to frozen accounts | Allowed |
| KYC fields | name, DOB, address, doc type, last-4 |
| MPIN | **No** |
| DRF schema | drf-spectacular |

No remaining architecture open questions for v1. Product copy (display name of the simulated bank) can stay `BankCore`.

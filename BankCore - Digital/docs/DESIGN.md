# BankCore — Design Document (FIRST TASK)

**Project:** BankCore — Digital Banking & UPI-Style Payment Platform  
**Type:** Production-style educational portfolio project  
**Status:** Phase 6 complete (transaction engine). Auth: [`AUTH.md`](AUTH.md). Customers: [`CUSTOMERS.md`](CUSTOMERS.md). Engine: [`ENGINE.md`](ENGINE.md).  
**Version:** 0.1 (product) + Architecture V2 + Schema v1 (binding)  
**Date:** 2026-08-23

---

## Simulation disclaimer (non-negotiable)

BankCore is **not** a real bank, **not** a real UPI system, and **not** connected to NPCI, IMPS, NEFT, RTGS, card networks, or any real-money settlement rail.

- No real customer funds
- No real bank accounts
- No real UPI IDs on the NPCI namespace
- No claim of RBI/PCI-DSS/ISO 27001 production compliance

UPI-style IDs, QR payloads, collect requests, and payment states are **educational simulations** of concepts used in digital payments. All money in this system is simulated ledger money inside a local MySQL database.

---

## Table of contents

1. [Product requirements (PRD)](#1-product-requirements-prd)
2. [Functional requirements](#2-functional-requirements)
3. [Non-functional requirements](#3-non-functional-requirements)
4. [User roles](#4-user-roles)
5. [User journeys](#5-user-journeys)
6. [Complete feature list](#6-complete-feature-list)
7. [System architecture](#7-system-architecture)
8. [Module architecture](#8-module-architecture)
9. [Database architecture](#9-database-architecture)
10. [API architecture](#10-api-architecture)
11. [Security architecture](#11-security-architecture)
12. [Transaction architecture](#12-transaction-architecture)
13. [Ledger architecture](#13-ledger-architecture)
14. [Payment state machine](#14-payment-state-machine)
15. [Development roadmap](#15-development-roadmap)
16. [Folder structure](#16-folder-structure)
17. [Testing strategy](#17-testing-strategy)
18. [Deployment strategy](#18-deployment-strategy)
19. [Project risks](#19-project-risks)
20. [Future scalability strategy](#20-future-scalability-strategy)

---

## 1. Product requirements (PRD)

### 1.1 Problem

Backend engineering portfolios often show CRUD apps. They rarely show:

- money as an invariant, not a field
- concurrency, locking, and idempotency
- double-entry bookkeeping
- a payment state machine
- RBAC + object-level authorization
- split between a system of record and a payment-facing gateway
- event logs that are not the financial source of truth

BankCore exists to demonstrate those skills in one coherent, runnable system.

### 1.2 Vision

A single simulated bank (“BankCore”) where a customer can open a savings/current account, complete a KYC simulation, send and request simulated money using a UPI-style ID or QR payload, and see an auditable ledger. An employee/admin can review customers, freeze accounts, inspect payments, and review rule-based risk flags.

### 1.3 Goals

| ID | Goal | Success signal |
|----|------|----------------|
| G1 | Correct simulated money movement | Concurrent transfers never overdraw; ledger balances; no silent balance PATCH |
| G2 | Teachable architecture | Clear Django vs FastAPI vs MySQL vs MongoDB responsibilities |
| G3 | Secure-enough portfolio API | JWT + RBAC + IDOR tests; no secrets in git |
| G4 | Honest presentation | README and UI always label simulation |
| G5 | Runnable locally | `docker compose up` + health checks + tests |

### 1.4 Non-goals (v1)

- Real UPI / NPCI / PSP integration
- Multi-bank switching, IMPS/NEFT/RTGS
- Loans, cards, cheques, FDs, interest posting
- Multi-currency FX
- Native mobile apps
- Production KYC vendor (Aadhaar/PAN APIs)
- Real SMS/email gateways (log + in-app notification only)
- Horizontal multi-region active-active writes
- Regulatory certification

### 1.5 Users

- **Customer** — owns profile, accounts, beneficiaries, UPI-style IDs, payments
- **Employee** — operations: KYC review, account freeze, payment investigation (no ledger edit)
- **Admin** — roles, system config, reports, risk review
- **System** — expiry jobs, reconciliation job, event writer

### 1.6 Primary use cases

1. Register → KYC simulation → open savings account → receive simulated deposit → send UPI-style payment
2. Create UPI-style ID → generate QR payload → another customer pays it
3. Request money (collect) → payer accepts → money moves → both see history
4. Admin freezes an account → subsequent debit attempts fail cleanly
5. Duplicate/replayed payment is rejected or returned identically (idempotent)
6. Reconciliation job flags any account whose cached balance ≠ ledger sum

### 1.7 Constraints

- Stack is fixed: Python 3.12+, Django, DRF, FastAPI, MySQL, MongoDB, HTML/CSS/JS, Docker, pytest
- Phase-gated development; do not skip financial invariants for speed
- One simulated bank, one currency for v1: **INR**
- Frontend is vanilla JS talking to real APIs (no fake balances after APIs exist)

### 1.8 Assumptions

- Single legal entity / single branch conceptually (`BANKCORE001`)
- Customers may have multiple accounts
- An account may have at most one **primary** UPI-style ID; additional IDs allowed but one default
- Self-payment via UPI-style ID is rejected
- Internal account-to-account transfer between own accounts is allowed
- Available balance = ledger-backed balance minus holds (v1: holds unused; available = balance unless frozen)

---

## 2. Functional requirements

IDs use `FR-<area>-<n>`. Priority: **P0** must ship, **P1** should ship, **P2** nice.

### 2.1 Identity and access

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-ID-01 | User can register with email, phone, password | P0 |
| FR-ID-02 | User can log in and receive access + refresh JWT | P0 |
| FR-ID-03 | User can log out (refresh token revoked) | P0 |
| FR-ID-04 | Access tokens expire; refresh rotates | P0 |
| FR-ID-05 | Passwords hashed with a slow algorithm (Argon2id or Django PBKDF2 as baseline; Argon2 preferred) | P0 |
| FR-ID-06 | Password change requires current password | P0 |
| FR-ID-07 | Password reset is **simulated** (token stored hashed, emailed to logs only) | P1 |
| FR-ID-08 | Failed logins tracked; account lock after N failures for T minutes | P0 |
| FR-ID-09 | Roles: `customer`, `employee`, `admin` | P0 |
| FR-ID-10 | Permissions are assigned to roles, not hardcoded only in views | P0 |
| FR-ID-11 | Object-level: customer may only access own resources | P0 |

### 2.2 Customer and KYC (simulation)

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-CU-01 | Customer profile: name, DOB, address, phone, email | P0 |
| FR-CU-02 | KYC record: document type, document last-4 (not full PAN/Aadhaar), status | P0 |
| FR-CU-03 | KYC statuses: `PENDING`, `SUBMITTED`, `VERIFIED`, `REJECTED` | P0 |
| FR-CU-04 | Account opening requires `VERIFIED` KYC | P0 |
| FR-CU-05 | Employee/admin can approve or reject KYC | P0 |
| FR-CU-06 | Customer status: `ACTIVE`, `SUSPENDED`, `CLOSED` | P0 |

### 2.3 Accounts

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-AC-01 | Account types: `SAVINGS`, `CURRENT` | P0 |
| FR-AC-02 | Unique account number generated by the system | P0 |
| FR-AC-03 | Cached `balance` and `available_balance` (DECIMAL); **not** writable via public API | P0 |
| FR-AC-04 | Statuses: `PENDING`, `ACTIVE`, `FROZEN`, `CLOSED` | P0 |
| FR-AC-05 | Freeze / unfreeze (employee/admin); freeze blocks debit | P0 |
| FR-AC-06 | Close account only if balance is zero | P0 |
| FR-AC-07 | Customer lists only own accounts | P0 |

### 2.4 Beneficiaries and UPI-style IDs

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-BN-01 | Customer can add/list/deactivate beneficiaries (name + account number or UPI-style ID) | P0 |
| FR-BN-02 | Cooling-off optional flag (P1); v1: immediate but audited | P1 |
| FR-UP-01 | Customer can create UPI-style ID `{handle}@bankcore` bound to one account | P0 |
| FR-UP-02 | IDs unique, case-insensitive, regex-validated | P0 |
| FR-UP-03 | Activate / deactivate ID; payments to inactive ID fail | P0 |
| FR-UP-04 | Resolve ID → account (authorized callers only; limited public payee name) | P0 |

### 2.5 Money movement

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-TX-01 | Simulated deposit (employee/admin or designated funding service; not a customer “set balance”) | P0 |
| FR-TX-02 | Simulated withdrawal from own account | P0 |
| FR-TX-03 | Internal transfer account → account (own or beneficiary) | P0 |
| FR-TX-04 | UPI-style send (pay by VPA) | P0 |
| FR-TX-05 | Payment request (collect); payee accepts/rejects | P0 |
| FR-TX-06 | Refund after SUCCESS | P0 |
| FR-TX-07 | Reversal of a successful payment (ops/system; distinct from customer refund) | P1 |
| FR-TX-08 | Daily debit limits per account / per customer | P0 |
| FR-TX-09 | Every mutation is idempotent via client `Idempotency-Key` | P0 |
| FR-TX-10 | Transaction history with filter, sort, pagination | P0 |
| FR-TX-11 | No public endpoint that sets balance | P0 |

### 2.6 Ledger, risk, notifications, admin

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-LD-01 | Every successful money movement posts ≥1 debit and ≥1 credit | P0 |
| FR-LD-02 | Ledger rows are insert-only | P0 |
| FR-LD-03 | Reconciliation job compares account.balance vs sum(ledger) | P0 |
| FR-NT-01 | In-app notifications for payment events | P0 |
| FR-RK-01 | Rule-based risk flags; admin review; no auto-block from opaque scores | P1 |
| FR-AD-01 | Admin dashboard APIs: users, accounts, transactions, freeze, reports | P0 |
| FR-RP-01 | Reports: daily volume, failure rates, top risk rules (read models) | P1 |

### 2.7 Platform

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-PL-01 | Versioned REST APIs (`/api/v1`, `/gateway/v1`) | P0 |
| FR-PL-02 | Health endpoints for Django, FastAPI, MySQL, MongoDB | P0 |
| FR-PL-03 | OpenAPI for FastAPI; DRF schema for Django | P0 |
| FR-PL-04 | Customer + admin HTML dashboards | P0 |

---

## 3. Non-functional requirements

| ID | Category | Requirement |
|----|----------|-------------|
| NFR-01 | Correctness | Financial writes are ACID; failed ops leave no partial debit |
| NFR-02 | Concurrency | Two parallel withdrawals of “almost all” funds: at most one succeeds if sum > balance |
| NFR-03 | Idempotency | Same key + same body returns the original result; same key + different body → 409 |
| NFR-04 | Auditability | Who/when/what for money and admin actions; ledger immutable |
| NFR-05 | Security | See §11; secrets from env; no passwords/JWTs in logs |
| NFR-06 | Consistency | MySQL is source of truth for money; MongoDB is best-effort event store |
| NFR-07 | Performance (dev) | Single-node Docker; p95 transfer < 300ms locally with 1k accounts (target, not SLA) |
| NFR-08 | Availability | Health checks; process restart; no claim of 99.9% |
| NFR-09 | Usability | Clear API errors `{code, message, details, correlation_id}` |
| NFR-10 | Observability | Structured logs + correlation IDs; Mongo API logs |
| NFR-11 | Maintainability | Services, not fat views; type hints; PEP 8 |
| NFR-12 | Testability | Concurrent and idempotency tests in CI |
| NFR-13 | Portability | Docker Compose is the supported run path |
| NFR-14 | Honesty | UI + README always say “simulation” |
| NFR-15 | Data | INR `DECIMAL(15,2)`; no float money |

---

## 4. User roles

### 4.1 Role matrix

| Capability | Customer | Employee | Admin | System |
|------------|----------|----------|-------|--------|
| Register / login | Yes | Seeded | Seeded | — |
| Own profile, accounts, txs | Yes | — | — | — |
| Other customers’ PII | No | Masked | Yes | — |
| Open account (self, after KYC) | Yes | Assist | Assist | — |
| Deposit (simulated funding) | No | Yes | Yes | Yes |
| Withdraw / transfer / UPI send | Own | No (unless dual-control later) | No money PATCH | Jobs only |
| Freeze / unfreeze | No | Yes | Yes | — |
| KYC approve/reject | Submit only | Yes | Yes | — |
| Manage roles | No | No | Yes | — |
| Read ledger | Own statement | Investigate | Yes | Recon job |
| Edit ledger | **Never** | **Never** | **Never** | **Never** |
| Risk review | No | Yes | Yes | Rule engine |
| Close account (zero balance) | Request | Execute | Execute | — |

### 4.2 Permission catalog (examples)

`identity.user.read`, `identity.role.manage`, `customers.profile.read_own`, `customers.kyc.review`, `banking.account.read_own`, `banking.account.freeze`, `banking.account.fund`, `payments.send`, `payments.collect`, `payments.refund`, `ledger.read`, `risk.review`, `reports.read`, `notifications.read_own`

Views check **permission + object ownership**. Role name alone is not enough.

### 4.3 Default seed

- One admin (`admin@bankcore.local`) from env on first boot (dev only)
- Optional demo customer in `development` settings, never in production settings

---

## 5. User journeys

### 5.1 Customer onboarding

```mermaid
flowchart TD
  A[Register] --> B[Verify email simulation]
  B --> C[Login]
  C --> D[Submit KYC]
  D --> E{Employee review}
  E -->|VERIFIED| F[Open SAVINGS or CURRENT]
  E -->|REJECTED| D
  F --> G[Account ACTIVE]
  G --> H[Create UPI-style ID]
  H --> I[Add beneficiary]
```

### 5.2 Send money (UPI-style)

```mermaid
sequenceDiagram
  actor Payer
  participant UI as Customer UI
  participant GW as FastAPI Gateway
  participant ENG as TransactionEngine
  participant DB as MySQL
  participant EV as MongoDB

  Payer->>UI: Pay user@bankcore, amount, pin-sim
  UI->>GW: POST /gateway/v1/payments (Idempotency-Key)
  GW->>GW: AuthZ + validate VPA + amount
  GW->>ENG: send_upi_payment(...)
  ENG->>DB: BEGIN; lock accounts; debit; credit; tx; ledger
  ENG->>DB: COMMIT
  ENG-->>EV: payment + notification events (after commit)
  GW-->>UI: SUCCESS + txn reference
  UI-->>Payer: Receipt
```

### 5.3 Collect (payment request)

1. Payee creates request to payer’s VPA or account  
2. Status `INITIATED`, expiry `now+N`  
3. Payer sees inbox, accepts or rejects  
4. Accept → same engine as send  
5. Expiry job → `EXPIRED` if still open  

### 5.4 Freeze

Employee freezes account → security event → subsequent debits fail with `ACCOUNT_FROZEN`; credits may be allowed (configurable; **v1: credits allowed, debits blocked**).

### 5.5 Refund

Payer/ops requests refund on `SUCCESS` payment → `REFUND_REQUESTED` → engine posts reverse legs → `REFUNDED`. Original row stays `SUCCESS`; refund is a new transaction linked by `related_transaction_id`.

---

## 6. Complete feature list

Mapped to the 35 business modules in the master prompt.

| # | Module | v1 scope |
|---|--------|----------|
| 1 | Authentication | JWT access/refresh, lockout, password change |
| 2 | User management | CRUD-ish for admin; self profile |
| 3 | Customer profiles | 1:1 with user for customers |
| 4 | KYC simulation | Document meta + status workflow |
| 5 | RBAC | Roles, permissions, object-level |
| 6 | Bank account management | Create, list, status |
| 7 | Savings | Type config + min balance optional |
| 8 | Current | Type config + higher limits |
| 9 | Freeze/unfreeze | Status + audit |
| 10 | Beneficiaries | Add / deactivate |
| 11 | UPI-style IDs | CRUD + resolve |
| 12 | QR simulation | Signed JSON payload → PNG via `qrcode` |
| 13 | Deposit simulation | Ops-only credit |
| 14 | Withdrawal simulation | Debit to cash/suspense account |
| 15 | Internal transfer | Account-to-account |
| 16 | UPI-style payment | Gateway send |
| 17 | Payment request | Collect + accept/reject |
| 18 | Transaction history | Filter/sort/page |
| 19 | Transaction status | State machine on payments; tx status on engine |
| 20 | Refund/reversal | Linked new txs |
| 21 | Daily limits | Per account type + overrides |
| 22 | Double-entry ledger | Immutable entries |
| 23 | Reconciliation | Command + report |
| 24 | Notifications | MySQL inbox + Mongo events |
| 25 | Audit logs | Mongo `activity_logs` / `security_events` |
| 26 | Security events | Login, lock, freeze |
| 27 | Fraud/risk flags | Rule engine + admin queue |
| 28 | Admin dashboard | HTML + APIs |
| 29 | Customer dashboard | HTML + APIs |
| 30 | Reports | Volume / status aggregates |
| 31 | Search/filter/sort/pagination | List endpoints |
| 32 | API docs | OpenAPI + DRF spectacular or equivalent |
| 33 | Automated testing | pytest + Django + concurrency |
| 34 | Docker | Compose stack |
| 35 | Deployment readiness | env, health, non-root, README |

**Explicitly deferred:** interest, overdraft, multi-currency, real notifications, PSP webhooks, mobile apps.

---

## 7. System architecture

### 7.1 Decision: modular monolith, two HTTP facades, one domain

BankCore is **not** a microservice mesh.

| Process | Framework | Responsibility |
|---------|-----------|----------------|
| `web` | Django + DRF | System of record APIs: identity, customers, accounts, beneficiaries, history, admin, notifications inbox |
| `gateway` | FastAPI | Payment-facing simulation: VPA pay, QR, collect, payment status — **orchestrates** the same Python transaction engine |
| `worker` | Django management commands / optional loop | Expiry, reconciliation, event retry |
| `db` | MySQL 8 | All financial and relational data |
| `mongo` | MongoDB 7 | Append-mostly events |
| `frontend` | Static HTML/CSS/JS | Served by Django in dev; nginx in compose |

**Why FastAPI exists:** to show a payment-gateway-style surface (OpenAPI-first, protocol-like payloads) **without** a second ledger.  
**Why Django exists:** ORM, auth, admin-friendly models, DRF, proven transaction/`select_for_update` usage.

```mermaid
flowchart LR
  subgraph clients
    CUI[Customer UI]
    AUI[Admin UI]
  end

  subgraph facades
    DRF[Django DRF /api/v1]
    FA[FastAPI /gateway/v1]
  end

  subgraph domain
    SVC[Shared services]
    ENG[TransactionEngine]
    LED[LedgerService]
    EVT[EventLogger]
  end

  subgraph data
    MY[(MySQL)]
    MO[(MongoDB)]
  end

  CUI --> DRF
  CUI --> FA
  AUI --> DRF
  DRF --> SVC
  FA --> SVC
  SVC --> ENG
  ENG --> LED
  ENG --> MY
  SVC --> EVT
  EVT --> MO
```

### 7.2 How Django and FastAPI communicate

**Chosen:** shared Python package + `django.setup()` in FastAPI lifespan.

- One codebase, two processes
- FastAPI does **not** reimplement SQLAlchemy models
- FastAPI routers call `services.payments` / `TransactionEngine`
- JWT secret and algorithms are shared via env
- No sync HTTP between Django and FastAPI for money (avoids distributed transactions)

**Rejected alternatives:**

| Alternative | Why not (v1) |
|-------------|--------------|
| FastAPI as pure BFF duplicating REST | Duplicate business logic |
| FastAPI HTTP-calls Django for every pay | Latency + dual failure modes + no shared DB tx |
| Two databases of truth | Reconciliation nightmare |
| Microservices + message bus | Out of scope complexity |

### 7.3 Process rules

1. **MySQL is the money authority.** Mongo write happens **after** commit (outbox-lite: `event_outbox` table in MySQL, worker ships to Mongo).
2. **No float.** `decimal.Decimal` only.
3. **No balance UPDATE outside TransactionEngine.**
4. **Views/routers are thin.** Validate, auth, call service, map errors.
5. **Architecture is frozen after Phase 1 contract.** Casual framework reshuffles are forbidden.

### 7.4 Layering

```
HTTP (DRF views / FastAPI routers)
  → Application services (use-cases)
    → Domain (money, state machine, limits)
      → Persistence (Django ORM)
      → Event outbox
```

---

## 8. Module architecture

### 8.1 Django apps

| App | Owns |
|-----|------|
| `common` | Base models, money field helpers, error codes, pagination, middleware |
| `identity` | User, Role, Permission, UserRole, refresh tokens, login attempts |
| `customers` | Customer, KycRecord |
| `banking` | AccountType, Account, Beneficiary, UpiId, TransactionLimit |
| `transactions` | Transaction, Deposit, Withdrawal, Transfer |
| `payments` | Payment, PaymentRequest, PaymentReversal, QrPayload |
| `ledger` | LedgerEntry, ReconciliationRun |
| `notifications` | Notification (inbox) |
| `risk` | RiskRule definitions (code), RiskReview (MySQL queue) |
| `reports` | Read-only aggregations |

### 8.2 Shared services (not apps)

| Service | Role |
|---------|------|
| `TransactionEngine` | Single writer for money |
| `LedgerService` | Pair posting + invariants |
| `PaymentService` | State machine + calls engine |
| `LimitService` | Daily limits |
| `IdempotencyService` | Key store |
| `EventLogger` | Outbox → Mongo |
| `RiskEngine` | Pure functions on facts → flags |
| `QrService` | Payload sign/verify + image |

### 8.3 FastAPI routers

`/gateway/v1/health`  
`/gateway/v1/payments` (send)  
`/gateway/v1/payments/{id}`  
`/gateway/v1/collect` (request money)  
`/gateway/v1/qr`  
`/gateway/v1/vpa/resolve` (limited)

Identity, KYC, account opening, freeze, admin stay on Django.

### 8.4 Dependency direction

```
gateway → services → apps.models
web     → services → apps.models
services ↛ gateway
apps.models ↛ HTTP layer
```

Circular imports are a design bug.

---

## 9. Database architecture

Phase 2 will freeze exact DDL. This section is the **logical** schema and placement rules.

### 9.1 Placement rules

| Data | Store | Why |
|------|-------|-----|
| Users, roles, customers, accounts, txs, ledger, limits, KYC, inbox notifications | **MySQL** | Relational integrity, unique constraints, ACID, FK, `SELECT FOR UPDATE` |
| Activity, security, API, fraud, notification **events** | **MongoDB** | High-volume, flexible metadata, not used to compute balances |
| Event outbox | **MySQL** | So events are not lost if Mongo is down |

**Forbidden:** storing balances or ledger in Mongo “to use Mongo.”

### 9.2 Money

- Type: `DECIMAL(15,2)`  
- Currency: `CHAR(3)` default `INR`  
- Application: `decimal.Decimal`; quantize `0.01`  
- Never `FLOAT`/`DOUBLE`  
- Amounts must be `> 0` for postings; no negative amount columns

### 9.3 Identity uniqueness

| Entity | Unique |
|--------|--------|
| Account number | Global unique, 12-digit + checksum, no reuse |
| UPI-style ID | Unique normalized (`LOWER(TRIM)`) |
| Transaction reference | Global unique `TXN` + ULID |
| Idempotency | Unique `(user_id, key)` |
| Email / phone | Unique where not null |
| Refresh token jti | Unique |

### 9.4 Logical tables (MySQL)

`users`, `roles`, `permissions`, `role_permissions`, `user_roles`,  
`refresh_tokens`, `login_attempts`,  
`customers`, `kyc_records`,  
`account_types`, `accounts`, `beneficiaries`, `upi_ids`,  
`transaction_limits`,  
`transactions`, `deposits`, `withdrawals`, `transfers`,  
`payments`, `payment_requests`, `payment_reversals`,  
`ledger_entries`,  
`notifications`,  
`idempotency_keys`, `event_outbox`,  
`reconciliation_runs`, `risk_reviews`

Soft delete: `deactivated_at` on users, beneficiaries, upi_ids.  
**Never** soft-delete transactions or ledger_entries.

### 9.5 Ledger row (conceptual)

`id`, `transaction_id`, `account_id`, `direction` (`DEBIT`|`CREDIT`), `amount`, `currency`, `balance_after` (optional snapshot), `created_at`  
No `updated_at`. No UPDATE/DELETE permission in app.

### 9.6 Mongo collections

Each document: `event_id`, `event_type`, `timestamp`, `user_id?`, `correlation_id`, `severity`, `metadata`, `ttl?`

Indexes: `timestamp`, `user_id+timestamp`, `correlation_id`, `event_type+timestamp`.

Retention (dev default): 30 days TTL; configurable.

### 9.7 Concurrency

- InnoDB row locks via `select_for_update()` on accounts in **account_id order** (deadlock avoidance)
- Unique idempotency insert as the first write
- Daily limit counters in a `daily_limit_usage` row locked with the account **or** derived from today’s ledger (v1: derived from txs to avoid dual counters; cache later)

### 9.8 ER (simplified)

```mermaid
erDiagram
  USER ||--o| CUSTOMER : has
  USER }o--o{ ROLE : user_roles
  ROLE }o--o{ PERMISSION : role_permissions
  CUSTOMER ||--|{ ACCOUNT : owns
  ACCOUNT }o--|| ACCOUNT_TYPE : type
  ACCOUNT ||--o{ UPI_ID : aliases
  CUSTOMER ||--o{ BENEFICIARY : saved
  ACCOUNT ||--|{ TRANSACTION : participates
  TRANSACTION ||--|{ LEDGER_ENTRY : posts
  TRANSACTION ||--o| PAYMENT : may_be
  PAYMENT ||--o| PAYMENT_REQUEST : from
  TRANSACTION ||--o{ TRANSACTION : related
```

Normalization: 3NF for core tables. Cached balances are a controlled denormalization, reconciled against ledger.

---

## 10. API architecture

### 10.1 Surfaces

| Base | Auth | Audience |
|------|------|----------|
| `/api/v1/` | Bearer access JWT | Customer + employee + admin |
| `/gateway/v1/` | Bearer access JWT | Customer payment operations |
| `/health/` and `/gateway/v1/health` | None (liveness) / token for ready details | Ops |
| `/admin/` | Django session (staff) | Superuser only, not for money edits |

### 10.2 Conventions

- JSON in/out, UTF-8
- `Idempotency-Key` header required on all money POST
- `X-Correlation-ID` accepted or generated
- Errors:

```json
{
  "error": {
    "code": "INSUFFICIENT_BALANCE",
    "message": "Available balance is insufficient.",
    "details": {"available": "100.00", "requested": "250.00"},
    "correlation_id": "01J..."
  }
}
```

- Pagination: cursor or limit/offset with `count`; default 20, max 100
- Datetimes: UTC ISO-8601
- Money: string decimals `"250.00"` to avoid JSON float

### 10.3 Representative endpoints (Django)

```
POST   /api/v1/auth/register
POST   /api/v1/auth/login
POST   /api/v1/auth/refresh
POST   /api/v1/auth/logout
POST   /api/v1/auth/password/change
GET    /api/v1/me
PATCH  /api/v1/me

POST   /api/v1/kyc
GET    /api/v1/kyc
POST   /api/v1/staff/kyc/{id}/approve
POST   /api/v1/staff/kyc/{id}/reject

POST   /api/v1/accounts
GET    /api/v1/accounts
GET    /api/v1/accounts/{id}
POST   /api/v1/staff/accounts/{id}/freeze
POST   /api/v1/staff/accounts/{id}/unfreeze
POST   /api/v1/staff/accounts/{id}/deposit

GET    /api/v1/beneficiaries
POST   /api/v1/beneficiaries
DELETE /api/v1/beneficiaries/{id}

POST   /api/v1/upi-ids
GET    /api/v1/upi-ids
POST   /api/v1/upi-ids/{id}/deactivate

POST   /api/v1/transfers
POST   /api/v1/withdrawals
GET    /api/v1/transactions
GET    /api/v1/transactions/{id}
GET    /api/v1/accounts/{id}/statement

GET    /api/v1/notifications
POST   /api/v1/notifications/{id}/read

GET    /api/v1/staff/risk-reviews
POST   /api/v1/staff/risk-reviews/{id}/resolve
GET    /api/v1/staff/reports/volume
```

### 10.4 Representative endpoints (FastAPI gateway)

```
POST /gateway/v1/payments
GET  /gateway/v1/payments/{id}
GET  /gateway/v1/payments
POST /gateway/v1/collect
POST /gateway/v1/collect/{id}/accept
POST /gateway/v1/collect/{id}/reject
POST /gateway/v1/qr
POST /gateway/v1/qr/pay
GET  /gateway/v1/vpa/{vpa}
POST /gateway/v1/payments/{id}/refund
```

Gateway payloads look protocol-like (`payer_vpa`, `payee_vpa`, `amount`, `note`, `expiry`) and always include `"simulation": true`.

### 10.5 Versioning

URL prefix `/v1`. Breaking change → `/v2`. Additive fields are non-breaking.

---

## 11. Security architecture

### 11.1 AuthN

- Access JWT: short-lived (15 min), claims: `sub`, `role`, `perms` (or load perms server-side — **v1: load from DB per request** to allow revoke)
- Refresh JWT: longer (7d), stored hashed by `jti`, rotation on use, reuse detection revokes family
- Algorithm: `HS256` in dev; design allows `RS256` later
- Passwords: Argon2id if available, else Django default hasher

### 11.2 AuthZ

- DRF permission classes + FastAPI dependencies
- Every object fetch: `customer_id == request.user.customer.id` unless staff permission
- Mass assignment: serializers/schemas with explicit allowlists; `balance` never writable
- IDOR tests are mandatory for accounts, txs, beneficiaries

### 11.3 Abuse

- Login rate limit + exponential lockout
- Payment rate limit per user
- CORS allowlist from env
- CSRF: JWT APIs are Bearer (no cookie auth for APIs). Django admin uses CSRF.
- Security headers: `nosniff`, `frame-deny`, HSTS only when HTTPS
- QR payloads HMAC-signed with server secret; expiry embedded

### 11.4 Data protection

- No full government IDs stored; last-4 + hash of normalized doc if needed
- Log redaction middleware
- Secrets only in env; `.env` gitignored
- Mongo must not receive request bodies that include passwords

### 11.5 Financial integrity as security

Replay → idempotency key + unique txn reference  
Double spend → row locks + balance check inside tx  
Privilege escalation → tests that customer cannot freeze or deposit  

---

## 12. Transaction architecture

### 12.1 Golden rule

**Balance is not CRUD.** The only writer is `TransactionEngine.execute(command)`.

### 12.2 Command types

`DEPOSIT`, `WITHDRAWAL`, `TRANSFER`, `UPI_PAY`, `UPI_COLLECT_FULFILL`, `REFUND`, `REVERSAL`

Each command: `command_id`, `type`, `amount`, `currency`, `source_account_id?`, `destination_account_id?`, `actor_user_id`, `idempotency_key`, `metadata`.

### 12.3 Pipeline (must match in code)

```
Authentication
→ Authorization
→ Schema validation
→ Amount/currency validation
→ Account validation (exist, status, currency)
→ Beneficiary / VPA validation
→ Limit validation
→ Idempotency reservation
→ BEGIN
→ Lock accounts in ascending id order
→ Re-read balances
→ Debit / credit cached balances
→ Insert transaction (status SUCCESS or PROCESSING→SUCCESS)
→ Insert ledger pair(s)
→ Write outbox events
→ COMMIT
→ Return response
```

Mongo/notifications after commit via worker. If worker lags, MySQL inbox notification can be written **inside** the same SQL transaction for user-visible reliability; Mongo clone is async.

### 12.4 Transaction record status

For engine txs: `POSTED` (success), `REJECTED` (never posted), `FAILED` (exception before post).  
A posted tx is not mutated to failed. Failures are either no row or `REJECTED` without ledger.

Payment-facing statuses are on `payments` (see §14), which **reference** a posted transaction when money moved.

### 12.5 Failure handling

| Case | Result |
|------|--------|
| Insufficient funds | `INSUFFICIENT_BALANCE`, no lock leftover |
| Frozen source | `ACCOUNT_FROZEN` |
| Closed / pending | `ACCOUNT_INVALID` |
| Bad VPA | `VPA_NOT_FOUND` |
| Self pay (UPI) | `SELF_PAYMENT_FORBIDDEN` |
| Duplicate key same body | Original response replayed |
| Duplicate key different body | `IDEMPOTENCY_CONFLICT` |
| Limit exceeded | `LIMIT_EXCEEDED` |
| DB error | rollback, `INTERNAL_ERROR` |
| Timeout | client retries with same key |

### 12.6 Preventing classic bugs

| Bug | Control |
|-----|---------|
| Double spend | `SELECT FOR UPDATE` + check available ≥ amount **after** lock |
| Duplicate payment | Unique idempotency + unique txn ref |
| Race | Locks in sorted order; no read-modify-write without lock |
| Lost update | Never update balance without lock; no `F()` increment without tx |
| Inconsistent balance | Ledger pair in same SQL tx; recon job |
| Partial post | Single SQL transaction; no Mongo in the same commit |

### 12.7 Internal accounts

System accounts (not customer-owned) for double-entry completeness:

- `CASH` / `EXTERNAL_FUNDING` — deposit/withdraw counterpart
- `CLEARING` — optional for payments (v1: direct customer-to-customer legs are enough)
- `SUSPENSE` — only if a future async path needs it (not used in v1 happy path)

Deposits: Debit `EXTERNAL_FUNDING`, Credit customer.  
Withdrawals: Debit customer, Credit `EXTERNAL_FUNDING`.  
Transfer/UPI: Debit payer, Credit payee.

### 12.8 Holds (v1)

No authorization-hold lifecycle in v1. `available_balance = balance` unless frozen (`available_balance = 0` for debit). Keeps the engine smaller; holds are a documented future extension.

---

## 13. Ledger architecture

### 13.1 Model

Classic double-entry: every posted financial event produces matching debit and credit **amounts**.

Invariant I1: `sum(debits) == sum(credits)` per `transaction_id`  
Invariant I2: `account.balance == opening + sum(credits) - sum(debits)` for that account  
Invariant I3: ledger rows never updated or deleted  
Invariant I4: no ledger without a transaction; no `POSTED` transaction without ledger

### 13.2 Relationship

| Concept | Meaning |
|---------|---------|
| Account.balance | Cached projection for fast read |
| Transaction | Business event (“why money moved”) |
| Ledger entry | Accounting line (one side of a journal) |
| Journal | The set of ledger entries for one transaction |
| Reconciliation | Proof that projection = journal |

### 13.3 Immutability

DB user for the app has no UPDATE/DELETE on `ledger_entries` (attempt in ops docs). ORM model overrides `save` to forbid updates. Admin UI is read-only for ledger.

### 13.4 Reconciliation

Command: `python manage.py reconcile`  

Detects:

- missing ledger for posted tx
- unpaired debit/credit
- amount mismatch
- cached balance ≠ computed
- duplicate entry ids (should be impossible)

Output stored in `reconciliation_runs`. Mismatches raise a **security/ops event**, not auto-fix of balances.

---

## 14. Payment state machine

Applies to **payments** (UPI-style send/collect/QR), not to raw deposits.

### 14.1 States

`INITIATED`, `PROCESSING`, `SUCCESS`, `FAILED`, `EXPIRED`, `REFUND_REQUESTED`, `REFUNDED`, `REVERSED`

### 14.2 Transitions

```mermaid
stateDiagram-v2
  [*] --> INITIATED
  INITIATED --> PROCESSING: accept / execute
  INITIATED --> EXPIRED: timeout
  INITIATED --> FAILED: validation reject
  PROCESSING --> SUCCESS: posted
  PROCESSING --> FAILED: engine reject / error
  PROCESSING --> EXPIRED: timeout before post
  SUCCESS --> REFUND_REQUESTED: customer/ops
  REFUND_REQUESTED --> REFUNDED: reverse legs posted
  REFUND_REQUESTED --> SUCCESS: refund rejected
  SUCCESS --> REVERSED: ops reversal posted
```

### 14.3 Illegal examples (must 409)

- `SUCCESS` → `INITIATED`
- `FAILED` → `SUCCESS` without a new payment
- `EXPIRED` → `PROCESSING`
- `REFUNDED` → `SUCCESS`
- Double accept of collect

Implementation: table of allowed pairs; `update ... where status=expected`.

### 14.4 Money vs status

Money moves **only** on transition into `SUCCESS`, `REFUNDED`, or `REVERSED` (each posts its own transaction). Status changes like `INITIATED` → `EXPIRED` do not touch balances.

---

## 15. Development roadmap

Aligned with the master prompt. **Do not start a phase until the previous is confirmed.**

| Phase | Name | Outcome | Code? |
|-------|------|---------|-------|
| 0 | **FIRST TASK — this document** | PRD + architecture | No |
| 1 | Architecture review | Architecture V2 + frozen contract | No |
| 2 | Database design | Full DDL, ER, Mongo collections | No models yet |
| 3 | Project setup | Repo, Docker, health, settings | Yes, no banking |
| 4 | Auth & authorization | JWT, RBAC, tests, security review | Yes |
| 5 | Customer, KYC, accounts | Profiles, accounts, freeze; no public balance PATCH | Yes |
| 6 | Transaction engine | Deposit/withdraw/transfer + concurrency tests | Yes |
| 7 | UPI-style layer | VPA, QR, collect, on top of engine | Yes |
| 8 | Ledger | If not fully embedded in 6, complete + recon | Yes |
| 9 | Mongo event system | Outbox worker + collections | Yes |
| 10 | FastAPI service | Gateway completed per contract | Yes |
| 11 | Frontend | Customer + admin dashboards | Yes |
| 12 | Fraud/risk simulation | Rules + admin review | Yes |
| 13 | Security audit | Findings + fixes | Yes |
| 14 | QA suite | Full pytest matrix | Yes |
| 15 | Docker & deployment | Hardened compose + docs | Yes |
| 16 | GitHub & resume | Honest README + bullets | Docs |
| 17 | Interview mastery | Questions from **actual** code | Docs |

**Note:** Phases 6–8 and 10 are coupled. Implementation may land ledger posting inside Phase 6 (recommended) and use Phase 8 to add recon + invariant tests; FastAPI gateway skeleton in Phase 3, real payment routes in Phases 7/10. The contract will pin this so we do not build two engines.

### 15.1 Recommended implementation grouping (still gated)

- Phase 6 **includes** ledger posting (otherwise engine is incomplete)
- Phase 8 **adds** recon, immutability guards, invariant tests
- Phase 3 **scaffolds** FastAPI health; Phase 10 **fills** gateway
- Phase 9 can start as soon as outbox exists (after 6)

---

## 16. Folder structure

```text
BankCore - Digital/
├── README.md
├── CONTRIBUTING.md                 # Phase 16
├── CHANGELOG.md                    # Phase 16
├── .env.example
├── .gitignore
├── pyproject.toml                  # or requirements.txt + requirements-dev.txt
├── docker-compose.yml
├── Dockerfile
├── docs/
│   ├── DESIGN.md                   # this file
│   ├── ARCHITECTURE_CONTRACT.md    # Phase 1
│   └── schema.md                   # Phase 2
├── bankcore/
│   ├── manage.py
│   ├── config/
│   │   ├── settings/
│   │   │   ├── base.py
│   │   │   ├── development.py
│   │   │   ├── test.py
│   │   │   └── production.py
│   │   ├── urls.py
│   │   ├── wsgi.py
│   │   └── asgi.py
│   ├── apps/
│   │   ├── common/
│   │   ├── identity/
│   │   ├── customers/
│   │   ├── banking/
│   │   ├── transactions/
│   │   ├── payments/
│   │   ├── ledger/
│   │   ├── notifications/
│   │   ├── risk/
│   │   └── reports/
│   └── services/
│       ├── transaction_engine.py
│       ├── ledger.py
│       ├── payments.py
│       ├── idempotency.py
│       ├── limits.py
│       ├── events.py
│       └── risk.py
├── gateway/
│   ├── main.py
│   ├── deps.py
│   ├── errors.py
│   ├── routers/
│   └── schemas/
├── frontend/
│   ├── customer/
│   └── admin/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── api/
│   ├── concurrency/
│   └── security/
└── infra/
    ├── nginx/
    └── mysql/
        └── init.sql                # system accounts seed
```

No banking logic in Phase 3 beyond empty apps and health.

---

## 17. Testing strategy

### 17.1 Philosophy

Meaningful tests over 100% line coverage. Financial and auth tests are non-negotiable.

### 17.2 Layers

| Layer | Tool | Focus |
|-------|------|-------|
| Unit | pytest | State machine, money, risk rules, serializers |
| Model/integration | Django TestCase + TransactionTestCase | Constraints, engine, ledger invariants |
| API | DRF APIClient + httpx | Status codes, IDOR, idempotency |
| Concurrency | threads/`concurrent.futures` + TransactionTestCase | Double spend |
| Security | dedicated tests | Lockout, mass assignment, role bypass |
| Gateway | FastAPI TestClient | JWT + pay orchestration |

### 17.3 Critical cases (from master prompt)

1. Successful payment  
2. Insufficient balance  
3. Duplicate request (idempotency)  
4. Concurrent payments  
5. Frozen account  
6. Invalid UPI-style ID  
7. Invalid beneficiary  
8. Transaction limit  
9. Rollback on mid-flight error  
10. Database failure simulated  
11. Unauthorized account access  
12. Privilege escalation attempt  
13. Expired payment  
14. Invalid state transition  
15. Refund  

### 17.4 Coverage target

- Engine + ledger + payments: high (80%+ of those packages)
- Views: all authz branches
- Do not chase 100% of Django boilerplate

### 17.5 Commands (planned)

```text
pytest -q
pytest tests/concurrency -q
pytest --cov=bankcore --cov=gateway --cov-report=term-missing
```

CI (later): compose MySQL + Mongo, run pytest.

---

## 18. Deployment strategy

### 18.1 Environments

`local` (compose) → `ci` → hypothetical `staging` → hypothetical `production`

v1 delivers **local Docker** production-*style* practices, not a cloud bill.

### 18.2 Compose services

`web` (Django), `gateway` (uvicorn), `db` (MySQL), `mongo`, `worker`, `nginx` (static + reverse proxy)

### 18.3 Practices

- Env vars for all secrets and DSNs
- Named volumes for MySQL/Mongo
- Healthchecks; `depends_on` with condition
- Migrations on web startup (dev) or init container (prod-style)
- Non-root user in Dockerfile
- Reverse proxy path routing: `/api/` → web, `/gateway/` → gateway, `/` → frontend

### 18.4 Production considerations (documented, not all implemented)

HTTPS, backup (`mysqldump` + mongodump), log aggregation, no debug, `DEBUG=0`, allowed hosts, secret rotation, scale **web/gateway** horizontally, **MySQL primary single writer**, worker replicas only for disjoint jobs.

---

## 19. Project risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Django + FastAPI duplicate logic | Split-brain balances | Shared engine only; contract forbids second writer |
| Mongo used for money | Incorrect “source of truth” | Placement rules; review checklist |
| Float money | Rounding bugs | DECIMAL + Decimal; tests |
| Skipping locks | Double spend | Concurrent tests in Phase 6 gate |
| Scope explosion (full UPI clone) | Unfinished project | Non-goals; simulation labels |
| KYC looks like real PII collection | Legal/ethics | Store last-4 only; fake data in seeds |
| JWT in logs | Token theft | Redaction tests |
| Phase 11 frontend before APIs | Fake data forever | Frontend consumes live APIs |
| Admin can PATCH balance | Destroys lesson | No serializer field; tests |
| Deadlocks | Random 500s | Sorted lock order |
| Outbox never drained | Silent missing audits | Worker health + tests |
| Over-claiming on resume | Integrity | Phase 16 explicit bans |

---

## 20. Future scalability strategy

v1 is a single-node monolith. Growth path **without rewriting the domain**:

1. **Vertical:** better MySQL indexes, covering indexes on `(account_id, created_at)` for statements  
2. **Read replicas:** history/report queries; writes stay on primary  
3. **Cache:** customer dashboard balances with short TTL, invalidated on post  
4. **Outbox → broker:** replace Mongo worker with Kafka/Rabbit **if** event volume needs it; Mongo can remain the query store  
5. **Split deploy:** run more `gateway` workers independently (already a separate process)  
6. **Holds and async PSP:** add `PENDING` authorization; still one engine  
7. **Sharding:** hash by `customer_id` only after single-primary saturates — not v1  
8. **RS256 + key rotation, audit SIEM export**  
9. **Multi-currency:** new accounts with `currency`; no silent FX  
10. **Interest/products:** new modules, same ledger

What we will **not** do “for scale”: premature Kubernetes, CQRS/event-sourcing rewrite, Mongo as ledger, microservices per table.

---

## Key decisions (pre-Phase-1)

1. **Modular monolith** with Django/DRF (core) + FastAPI (payment gateway facade).  
2. **Shared TransactionEngine** is the only money writer.  
3. **MySQL = money and relational truth; MongoDB = events.**  
4. **MySQL outbox** then Mongo (no dual-commit).  
5. **INR DECIMAL(15,2)**; money as JSON strings.  
6. **Ledger posting in the same SQL transaction as balance updates.**  
7. **Permissions + ownership**, not role checks alone.  
8. **No public balance modification API.**  
9. **Payment state machine is separate from posted transaction immutability.**  
10. **Honest simulation labeling** everywhere.

---

## Open questions (defaults proposed)

These can be confirmed in Phase 1. Defaults are in **bold**.

1. FastAPI sharing Django ORM vs HTTP to Django? → **shared ORM**  
2. Argon2 vs PBKDF2? → **Argon2id if extra dep OK, else Django default**  
3. Collect requests allow pay-by-account-number or VPA only? → **both**  
4. Credits to frozen accounts? → **allow credits, block debits**  
5. Minimum KYC fields? → **name, DOB, address, doc type, last-4**  
6. Pin/MPIN simulation? → **optional header, hashed on customer; not real 2FA**  
7. Django spectacular vs coreapi? → **drf-spectacular**

---

## What happens next

Phase 12 is complete. **Do not start the security audit until Phase 13 is confirmed.**

Product deltas from Architecture V2 still hold: no MPIN, no email-verify gate, no `available_balance` column, no persisted `PROCESSING`, no negative customer balances, nginx from Phase 3.

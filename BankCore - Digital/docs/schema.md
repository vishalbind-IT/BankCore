# BankCore — Database Schema (Phase 2)

**Role:** Senior Financial Database Architect  
**Status:** Schema frozen. **No Django models in this phase.**  
**Binding:** [`ARCHITECTURE_CONTRACT.md`](ARCHITECTURE_CONTRACT.md) + this file + [`schema.sql`](schema.sql)  
**Engine:** MySQL 8.0+ InnoDB, `utf8mb4` / `utf8mb4_0900_ai_ci`  
**Events:** MongoDB 7.x (derived only)

If this document and `DESIGN.md` §9 disagree, **this schema + the contract win.**

---

## 1. Placement (why each store)

| Dataset | Store | Why |
|---------|-------|-----|
| Users, RBAC, tokens, lockout | MySQL | Unique email/jti, FKs, lockout must survive Mongo TTL |
| Customers, KYC | MySQL | 1:1 user, status CAS, staff review |
| Accounts, UPI IDs, beneficiaries, limits | MySQL | Unique account numbers / VPAs; `SELECT FOR UPDATE` |
| Transactions, type detail, payments, ledger | MySQL | ACID money; unique references; CAS status |
| Inbox notifications | MySQL | User-visible, same COMMIT as money |
| Idempotency keys, outbox | MySQL | Must roll back with money |
| Risk **reviews** (workflow) | MySQL | Assignee, status, FK to tx/payment |
| Reconciliation runs | MySQL | Durable ops record |
| Django cache table | MySQL | Rate-limit ceilings without Redis |
| Activity / security / API / fraud / notification **events** | MongoDB | High volume, flexible metadata, **not** authority |
| Balances, ledger, payment status, lockout counters | **Never Mongo** | Contract 3.9 / 9.2 |

---

## 2. Special analysis (required)

### 2.1 Money datatype

- SQL: `DECIMAL(15,2) NOT NULL` — never `FLOAT`, `DOUBLE`, or `INTEGER` paise (hidden scale bugs in APIs).
- Python: `decimal.Decimal` quantized to `0.01` (`ROUND_HALF_EVEN`).
- JSON: string `"250.00"`.
- Currency: `CHAR(3)` default `'INR'`. v1 has no FX; `CHECK (currency = 'INR')` on money tables.

### 2.2 Decimal precision

- 15 digits, 2 fraction = max `9999999999999.99` (~10¹³ rupees). Enough for a simulated bank.
- `CHECK (amount > 0)` on postings and payment amounts (no negative amount columns; direction carries sign).
- Cached `accounts.balance` is `DECIMAL(15,2)`. Customer rows additionally satisfy `NOT (is_system = 0 AND balance < 0)`.
- `EXTERNAL_FUNDING` (`is_system = 1`) **may** be negative (counterpart). No CHECK on its sign.

### 2.3 Account number uniqueness

- `accounts.account_number CHAR(12)` `CHARACTER SET ascii COLLATE ascii_bin` **UNIQUE**, never reused (including after `CLOSED`).
- Format (application): 11 digits + Luhn check digit. System account: `000000000001`.
- Generation is **not** `AUTO_INCREMENT`. App retries on rare collision.

### 2.4 UPI-style ID uniqueness

- Store display `vpa` and `vpa_normalized` = `LOWER(TRIM(vpa))`.
- `UNIQUE (vpa_normalized)` globally, including deactivated IDs (same policy as email: no reuse → no hijack).
- Pattern (app): `^[a-z0-9._-]{3,256}@bankcore$`.
- Deactivate with `deactivated_at` + `status = INACTIVE`. Payments to inactive VPA fail at resolve time.

### 2.5 Transaction reference uniqueness

- `transactions.reference VARCHAR(32)` **UNIQUE**, public, format `TXN` + Crockford ULID (26) = 29 chars.
- PK is a separate UUID. Clients and receipts show `reference`, never raw UUID if we can help it.
- Failed attempts insert **no** row (contract 6.1), so the unique index is not polluted by rejects.

### 2.6 Idempotency keys

- Table `idempotency_keys`. Unique `(actor_user_id, idempotency_key)`.
- `request_hash CHAR(64)` = SHA-256 hex of canonical JSON body.
- Insert of the unique pair is the **first write inside `BEGIN`**. InnoDB holds a unique lock until `COMMIT`/`ROLLBACK`, serializing duplicates.
- `response_code` + `response_body` (JSON) updated in the same transaction before `COMMIT`. Application must not commit a null response.
- Same key + different hash → app returns `409 IDEMPOTENCY_CONFLICT` (winner already committed with another hash).
- Scope: money POSTs only (contract §12).

### 2.7 Ledger consistency

Invariants (enforced by engine + tests; DB helps):

| ID | Invariant | DB help |
|----|-----------|---------|
| I1 | Per `transaction_id`, `SUM(DEBIT amount) = SUM(CREDIT amount)` | `UNIQUE (transaction_id, direction)` ⇒ exactly one DEBIT and one CREDIT in v1 |
| I2 | `accounts.balance = SUM(CREDIT) − SUM(DEBIT)` for that account | recon job; `balance_after` on every line |
| I3 | Ledger insert-only | no `updated_at`; app MUST NOT UPDATE/DELETE; no admin |
| I4 | Every `POSTED` tx has ledger; no ledger without tx | `ledger_entries.transaction_id` `NOT NULL` FK `RESTRICT` |

Wallet convention: CREDIT increases `accounts.balance`, DEBIT decreases it.

### 2.8 Foreign-key integrity

- Engine: InnoDB. All money FKs `ON DELETE RESTRICT ON UPDATE RESTRICT`.
- Users are deactivated, never deleted, so FKs to `users` never cascade-erase history.
- `accounts.customer_id` NULL **iff** `is_system = 1` (CHECK).
- Type-detail tables (`deposits`, `withdrawals`, `transfers`, `payment_reversals`) PK = `transaction_id` FK to `transactions` (1:1).
- `payments.transaction_id` NULL until money posts (collect `INITIATED`).

### 2.9 Database locking

- Isolation: MySQL default **REPEATABLE READ**. Balance correctness comes from **row locks**, not from snapshot isolation.
- Money path: `SELECT … FROM accounts WHERE id IN (…) ORDER BY id ASC FOR UPDATE`.
- Sorted PK order ⇒ no AB-BA deadlocks between two transfers.
- Collect expiry worker: `SELECT … FROM payments WHERE status='INITIATED' AND expires_at <= UTC NOW() ORDER BY id FOR UPDATE SKIP LOCKED` then CAS.
- Do **not** lock Mongo. Do **not** lock `ledger_entries` for posting (insert-only).
- Daily limit `SUM` runs **after** the account locks so concurrent debits cannot both pass a stale total.

### 2.10 Concurrency

| Scenario | Mechanism |
|----------|-----------|
| Double spend | `FOR UPDATE` on source + check `balance >= amount` |
| Duplicate pay | Unique idempotency insert (waits, then replay or 409) |
| Two collects on same payment | CAS `UPDATE payments SET status='SUCCESS' WHERE id=? AND status='INITIATED'` (0 rows → 409) |
| Refund vs spend | Lock payee account; if `balance < amount` → `REFUND_REQUESTED`, no negative |
| Unique VPA / account number | Unique index, retry generate |
| Outbox vs money | Same SQL tx; Mongo after commit |

### 2.11 Soft deletion

| Entity | How |
|--------|-----|
| Users | `deactivated_at` + `is_active=0`. **Email still unique** (not freed). |
| Beneficiaries | `deactivated_at`, `status=INACTIVE` |
| UPI IDs | `deactivated_at`, `status=INACTIVE`; normalized VPA still unique |
| Accounts | `status=CLOSED` (not deleted). Number never reused. |
| Transactions, ledger, payments that posted | **Hard history. No soft delete. No hard delete.** |
| Refresh tokens | `revoked_at` (or row kept until expiry) |

No `ON DELETE CASCADE` on financial tables.

### 2.12 Auditability

| Concern | Where |
|---------|-------|
| Who moved money | `transactions.actor_user_id`, `posted_at`, `correlation_id` |
| Why | `type` + detail row + optional `note` |
| Accounting | `ledger_entries` with `balance_after` |
| Payment protocol | `payments` status CAS + `updated_at` |
| Freeze | `accounts.frozen_at`, `frozen_by_id`, `freeze_reason` |
| KYC decision | `kyc_records.reviewed_by_id`, `reviewed_at` |
| Auth | `login_attempts` (MySQL, durable) + `security_events` (Mongo copy) |
| Staff risk | `risk_reviews` (MySQL) |
| Ops stream | `event_outbox` → Mongo (TTL; **not** the money audit) |

Money audit **survives Mongo TTL** because it lives in MySQL.

---

## 3. ER diagrams

### 3.1 Identity and customer

```mermaid
erDiagram
  users ||--o| customers : "1:1"
  users ||--|{ user_roles : has
  roles ||--|{ user_roles : grants
  roles ||--|{ role_permissions : has
  permissions ||--|{ role_permissions : granted
  users ||--|{ refresh_tokens : issues
  users ||--o{ login_attempts : records
  customers ||--|{ kyc_records : submits
```

### 3.2 Banking and money (system of record)

```mermaid
erDiagram
  customers ||--|{ accounts : owns
  account_types ||--|{ accounts : classifies
  accounts ||--|{ upi_ids : aliases
  customers ||--|{ beneficiaries : saved
  accounts ||--o| transaction_limits : override
  accounts ||--|{ ledger_entries : projects
  transactions ||--|{ ledger_entries : posts
  transactions ||--o| deposits : detail
  transactions ||--o| withdrawals : detail
  transactions ||--o| transfers : detail
  transactions ||--o| payment_reversals : detail
  transactions ||--o| payments : "posted by"
  payments ||--o| payment_requests : collect
  users ||--|{ idempotency_keys : actor
  users ||--|{ notifications : inbox
  transactions ||--o{ event_outbox : "same SQL tx"
```

`EXTERNAL_FUNDING` is a row in `accounts` (`is_system=1`, `customer_id` NULL), not a separate entity.

---

## 4. Relationship explanation

1. **User ↔ Customer:** optional 1:1. Staff users have no customer row. Customers always have a user (login).
2. **User ↔ Roles:** M:N. v1 expects one role per user; the table allows more without a migration.
3. **Customer ↔ Accounts:** 1:N. Multiple SAVINGS/CURRENT. System account has no customer.
4. **Account ↔ UPI IDs:** 1:N. At most one `is_primary=1` **per account** (enforced in app; MySQL has no partial unique). Deactivated VPAs remain unique.
5. **Transaction header ↔ detail:** 1:1 subtype. `type` on the header tells which detail table. Engine writes header + matching detail + two ledger lines together.
6. **Transaction ↔ Accounts:** `source_account_id` = wallet **DEBIT** side; `destination_account_id` = wallet **CREDIT** side. Both NOT NULL.
7. **Payment ↔ Transaction:** 0..1. Collect `INITIATED` has no tx. Send/QR/accept/refund/reversal that move money set `transaction_id`.
8. **Payment ↔ Payment request:** 1:1 only when `kind=COLLECT`.
9. **Refund/reversal:** new `transactions` row with `related_transaction_id` pointing at the original POSTED tx. Original row never changes status (stays `POSTED`). Payment row CAS to `REFUNDED` / `REVERSED`.
10. **Idempotency:** belongs to **actor user**, not to account (staff deposit keys off the employee).
11. **Outbox:** independent of Mongo; FK-less JSON payload plus optional `aggregate_id` for ops (no FK so a future event type cannot block money).

---

## 5. Table catalog

Conventions (all tables unless noted):

- PK `id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin` (UUID v4 string with hyphens), supplied by the app.
- Timestamps `DATETIME(6)` UTC. `DEFAULT CURRENT_TIMESTAMP(6)`. `updated_at` uses `ON UPDATE CURRENT_TIMESTAMP(6)` only on mutable tables.
- Booleans: `TINYINT(1)` 0/1.
- No `available_balance` column.

### 5.1 `users`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) ascii_bin | N | | PK |
| email | VARCHAR(254) | N | | UNIQUE, stored lowercased |
| phone | VARCHAR(16) | Y | NULL | UNIQUE (MySQL allows many NULLs), E.164 |
| password | VARCHAR(128) | N | | Django hasher string (Argon2id) |
| is_active | TINYINT(1) | N | 1 | Django + deactivation |
| is_staff | TINYINT(1) | N | 0 | Django Admin only; not API role |
| is_superuser | TINYINT(1) | N | 0 | Django Admin only |
| last_login | DATETIME(6) | Y | NULL | |
| locked_until | DATETIME(6) | Y | NULL | Auth lockout; money uses customer/account status |
| deactivated_at | DATETIME(6) | Y | NULL | Soft delete; email **not** freed |
| created_at | DATETIME(6) | N | now | Django `date_joined` maps here |
| updated_at | DATETIME(6) | N | now | |

Indexes: `PRIMARY (id)`, `UNIQUE (email)`, `UNIQUE (phone)`, `INDEX (locked_until)`.

### 5.2 `roles`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| code | VARCHAR(32) | N | | UNIQUE: `customer`, `employee`, `admin` |
| name | VARCHAR(64) | N | | |
| created_at | DATETIME(6) | N | now | |

### 5.3 `permissions`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| code | VARCHAR(64) | N | | UNIQUE; contract catalog |
| description | VARCHAR(255) | N | | |
| created_at | DATETIME(6) | N | now | |

### 5.4 `role_permissions`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| role_id | CHAR(36) | N | | FK roles RESTRICT |
| permission_id | CHAR(36) | N | | FK permissions RESTRICT |
| created_at | DATETIME(6) | N | now | |

UNIQUE `(role_id, permission_id)`.

### 5.5 `user_roles`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| user_id | CHAR(36) | N | | FK users RESTRICT |
| role_id | CHAR(36) | N | | FK roles RESTRICT |
| created_at | DATETIME(6) | N | now | |

UNIQUE `(user_id, role_id)`.

### 5.6 `refresh_tokens`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| user_id | CHAR(36) | N | | FK users RESTRICT |
| jti_hash | CHAR(64) ascii_bin | N | | UNIQUE, SHA-256 of jti (never store raw) |
| family_id | CHAR(36) | N | | reuse of rotated jti revokes family |
| revoked_at | DATETIME(6) | Y | NULL | |
| expires_at | DATETIME(6) | N | | |
| created_at | DATETIME(6) | N | now | |
| user_agent | VARCHAR(255) | Y | NULL | |
| ip | VARCHAR(45) | Y | NULL | |

Indexes: `UNIQUE (jti_hash)`, `INDEX (user_id, expires_at)`, `INDEX (family_id)`.

### 5.7 `login_attempts`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| user_id | CHAR(36) | Y | NULL | FK users SET NULL (unknown email) |
| email_attempted | VARCHAR(254) | N | | lowercased |
| ip | VARCHAR(45) | Y | NULL | |
| success | TINYINT(1) | N | | |
| created_at | DATETIME(6) | N | now | insert-only |

Indexes: `(user_id, created_at)`, `(email_attempted, created_at)`, `(ip, created_at)`.  
**No `updated_at`.** Lockout source of truth with `users.locked_until`.

### 5.8 `password_reset_tokens` (P1)

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| user_id | CHAR(36) | N | | FK users RESTRICT |
| token_hash | CHAR(64) | N | | UNIQUE, hashed; raw token only in logs simulation |
| expires_at | DATETIME(6) | N | | |
| used_at | DATETIME(6) | Y | NULL | |
| created_at | DATETIME(6) | N | now | |

### 5.9 `customers`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| user_id | CHAR(36) | N | | UNIQUE FK users |
| full_name | VARCHAR(120) | N | | |
| date_of_birth | DATE | N | | |
| address_line1 | VARCHAR(128) | N | | |
| address_line2 | VARCHAR(128) | Y | NULL | |
| city | VARCHAR(64) | N | | |
| state | VARCHAR(64) | N | | |
| postal_code | VARCHAR(16) | N | | |
| country | CHAR(2) | N | `'IN'` | ISO 3166-1 |
| status | VARCHAR(16) | N | `'ACTIVE'` | ACTIVE\|SUSPENDED\|CLOSED |
| created_at / updated_at | DATETIME(6) | N | now | |

CHECK `status IN ('ACTIVE','SUSPENDED','CLOSED')`. Email/phone live on `users` (no duplicate).

### 5.10 `kyc_records`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| customer_id | CHAR(36) | N | | FK customers |
| document_type | VARCHAR(16) | N | | PAN\|AADHAAR\|PASSPORT\|OTHER (simulated) |
| document_last4 | CHAR(4) | N | | **not** full ID |
| document_hash | CHAR(64) | Y | NULL | hash of normalized mock ID |
| status | VARCHAR(16) | N | `'PENDING'` | PENDING\|SUBMITTED\|VERIFIED\|REJECTED |
| submitted_at | DATETIME(6) | Y | NULL | |
| reviewed_at | DATETIME(6) | Y | NULL | |
| reviewed_by_id | CHAR(36) | Y | NULL | FK users |
| rejection_reason | VARCHAR(255) | Y | NULL | |
| created_at / updated_at | DATETIME(6) | N | now | |

Index `(customer_id, created_at)`, `(status)`. Multiple rows over time; account open requires a `VERIFIED` row.

### 5.11 `account_types`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| code | VARCHAR(16) | N | | UNIQUE: SAVINGS, CURRENT, SYSTEM |
| name | VARCHAR(64) | N | | |
| min_balance | DECIMAL(15,2) | N | 0.00 | informational in v1 |
| daily_debit_limit | DECIMAL(15,2) | N | | |
| max_txn_amount | DECIMAL(15,2) | N | | per posting |
| customer_openable | TINYINT(1) | N | 1 | SYSTEM = 0 |
| created_at | DATETIME(6) | N | now | |

### 5.12 `accounts`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| customer_id | CHAR(36) | Y | NULL | FK customers; NULL iff system |
| account_type_id | CHAR(36) | N | | FK account_types |
| account_number | CHAR(12) ascii_bin | N | | UNIQUE, never reused |
| is_system | TINYINT(1) | N | 0 | |
| system_guard | TINYINT GENERATED | Y | | `1` if system else NULL; UNIQUE ⇒ one system account |
| status | VARCHAR(16) | N | `'ACTIVE'` | ACTIVE\|FROZEN\|CLOSED |
| balance | DECIMAL(15,2) | N | 0.00 | cached; engine-only writer |
| currency | CHAR(3) | N | `'INR'` | |
| opened_at | DATETIME(6) | N | now | |
| frozen_at | DATETIME(6) | Y | NULL | |
| frozen_by_id | CHAR(36) | Y | NULL | FK users |
| freeze_reason | VARCHAR(255) | Y | NULL | |
| closed_at | DATETIME(6) | Y | NULL | |
| closed_by_id | CHAR(36) | Y | NULL | FK users | |
| created_at / updated_at | DATETIME(6) | N | now | |

CHECKs:

- `status IN ('ACTIVE','FROZEN','CLOSED')`
- `currency = 'INR'`
- `(is_system = 1 AND customer_id IS NULL) OR (is_system = 0 AND customer_id IS NOT NULL)`
- `NOT (is_system = 0 AND balance < 0)`

**No `available_balance`.** Indexes: `UNIQUE (account_number)`, `(customer_id, status)`, `UNIQUE (system_guard)`.

### 5.13 `beneficiaries`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| customer_id | CHAR(36) | N | | FK customers |
| nickname | VARCHAR(64) | N | | |
| account_number | CHAR(12) | Y | NULL | |
| vpa | VARCHAR(265) | Y | NULL | |
| payee_account_id | CHAR(36) | Y | NULL | FK accounts if resolved internal |
| status | VARCHAR(16) | N | `'ACTIVE'` | ACTIVE\|INACTIVE |
| deactivated_at | DATETIME(6) | Y | NULL | |
| created_at / updated_at | DATETIME(6) | N | now | |

CHECK: `account_number IS NOT NULL OR vpa IS NOT NULL`.

### 5.14 `upi_ids`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| customer_id | CHAR(36) | N | | FK customers |
| account_id | CHAR(36) | N | | FK accounts |
| vpa | VARCHAR(265) | N | | display |
| vpa_normalized | VARCHAR(265) | N | | UNIQUE, lowercase |
| is_primary | TINYINT(1) | N | 0 | one primary per account in app |
| status | VARCHAR(16) | N | `'ACTIVE'` | ACTIVE\|INACTIVE |
| deactivated_at | DATETIME(6) | Y | NULL | |
| created_at / updated_at | DATETIME(6) | N | now | |

### 5.15 `transaction_limits`

Per-account **override**. If missing, use `account_types.daily_debit_limit` / `max_txn_amount`.

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| account_id | CHAR(36) | N | | UNIQUE FK accounts |
| daily_debit_limit | DECIMAL(15,2) | N | | |
| max_txn_amount | DECIMAL(15,2) | N | | |
| currency | CHAR(3) | N | `'INR'` | |
| created_at / updated_at | DATETIME(6) | N | now | |

No `daily_limit_usage` table (contract CHG-13).

### 5.16 `transactions` (header, insert-only)

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| reference | VARCHAR(32) ascii_bin | N | | UNIQUE, `TXN`+ULID |
| type | VARCHAR(32) | N | | DEPOSIT, WITHDRAWAL, TRANSFER, UPI_PAY, UPI_COLLECT_FULFILL, REFUND, REVERSAL |
| status | VARCHAR(16) | N | `'POSTED'` | v1 **POSTED only** |
| amount | DECIMAL(15,2) | N | | `> 0` |
| currency | CHAR(3) | N | `'INR'` | |
| source_account_id | CHAR(36) | N | | FK accounts; **DEBIT** side |
| destination_account_id | CHAR(36) | N | | FK accounts; **CREDIT** side |
| actor_user_id | CHAR(36) | N | | FK users |
| related_transaction_id | CHAR(36) | Y | NULL | FK transactions (refund/reversal) |
| correlation_id | CHAR(36) | N | | |
| note | VARCHAR(140) | Y | NULL | |
| posted_at | DATETIME(6) | N | now | |
| created_at | DATETIME(6) | N | now | **no updated_at** |

CHECK: `status = 'POSTED'`, `amount > 0`, `currency = 'INR'`, `source_account_id <> destination_account_id`.

Indexes: `UNIQUE (reference)`, `(source_account_id, posted_at)`, `(destination_account_id, posted_at)`, `(actor_user_id, posted_at)`, `(type, posted_at)`, `(correlation_id)`, `(related_transaction_id)`.

`(source_account_id, posted_at)` is the **daily debit limit** index.

### 5.17 Detail tables (1:1, engine-only)

**`deposits`** PK `transaction_id` FK transactions. Columns: `account_id` (credited customer), `funding_account_id` (EXTERNAL_FUNDING), `initiated_by_user_id`, `remark`, `created_at`.

**`withdrawals`** PK `transaction_id`. Columns: `account_id` (debited customer), `funding_account_id`, `created_at`.

**`transfers`** PK `transaction_id`. Columns: `source_account_id`, `destination_account_id`, `beneficiary_id` NULL, `created_at`.

**`payment_reversals`** PK `transaction_id`. Columns: `original_transaction_id`, `original_payment_id` NULL, `reason`, `reversed_by_user_id`, `created_at`.

These tables are **not** balance authorities. No UPDATE.

### 5.18 `payments`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| kind | VARCHAR(16) | N | | SEND \| COLLECT |
| channel | VARCHAR(16) | N | | VPA \| QR \| ACCOUNT |
| status | VARCHAR(24) | N | | see contract §6.5; **not PROCESSING** |
| amount / currency | DECIMAL(15,2) / CHAR(3) | N | INR | `amount > 0` |
| payer_account_id | CHAR(36) | Y | NULL | set when known (collect may start from VPA) |
| payee_account_id | CHAR(36) | Y | NULL | |
| payer_vpa_normalized | VARCHAR(265) | Y | NULL | |
| payee_vpa_normalized | VARCHAR(265) | Y | NULL | |
| transaction_id | CHAR(36) | Y | NULL | UNIQUE FK; NULL until posted |
| related_payment_id | CHAR(36) | Y | NULL | refund links to original payment |
| expires_at | DATETIME(6) | Y | NULL | collect |
| note | VARCHAR(140) | Y | NULL | |
| actor_user_id | CHAR(36) | N | | |
| correlation_id | CHAR(36) | N | | |
| simulation | TINYINT(1) | N | 1 | MUST stay 1 |
| created_at / updated_at | DATETIME(6) | N | now | CAS updates status |

CHECK status IN  
`('INITIATED','SUCCESS','FAILED','EXPIRED','REFUND_REQUESTED','REFUNDED','REVERSED')`.

Index `(status, expires_at)` for the expiry worker; `(payer_account_id, created_at)`; `(payee_account_id, created_at)`.

Send/QR: inserted as `SUCCESS` with `transaction_id` in the money SQL tx.  
Collect: inserted as `INITIATED` without `transaction_id`.

### 5.19 `payment_requests`

1:1 with `payments.kind = COLLECT`.

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| payment_id | CHAR(36) | N | | PK FK payments |
| requester_account_id | CHAR(36) | N | | FK accounts (payee) |
| payer_account_id | CHAR(36) | Y | NULL | resolved on accept if needed |
| expires_at | DATETIME(6) | N | | denormalized from payment |
| accepted_at | DATETIME(6) | Y | NULL | |
| accepted_by_user_id | CHAR(36) | Y | NULL | |
| rejected_at | DATETIME(6) | Y | NULL | |
| created_at | DATETIME(6) | N | now | |

### 5.20 `ledger_entries` (insert-only)

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| transaction_id | CHAR(36) | N | | FK transactions RESTRICT |
| account_id | CHAR(36) | N | | FK accounts RESTRICT |
| direction | VARCHAR(8) | N | | DEBIT \| CREDIT |
| amount | DECIMAL(15,2) | N | | `> 0` |
| currency | CHAR(3) | N | `'INR'` | |
| balance_after | DECIMAL(15,2) | N | | **required**; that account after this line |
| created_at | DATETIME(6) | N | now | **no updated_at** |

UNIQUE `(transaction_id, direction)` — v1 exactly one debit and one credit.  
UNIQUE `(transaction_id, account_id)` — no two lines on the same account in one tx.  
INDEX `(account_id, created_at)` — statements + recon.

### 5.21 `notifications` (inbox, MySQL)

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| user_id | CHAR(36) | N | | FK users |
| kind | VARCHAR(32) | N | | PAYMENT, DEPOSIT, FREEZE, … |
| title | VARCHAR(120) | N | | |
| body | VARCHAR(512) | N | | no secrets |
| read_at | DATETIME(6) | Y | NULL | |
| related_transaction_id | CHAR(36) | Y | NULL | |
| related_payment_id | CHAR(36) | Y | NULL | |
| created_at | DATETIME(6) | N | now | |

Written in the **same SQL transaction** as money. Mongo `notification_events` is the async copy.

### 5.22 `idempotency_keys`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| actor_user_id | CHAR(36) | N | | FK users |
| idempotency_key | VARCHAR(255) | N | | client header |
| request_hash | CHAR(64) ascii_bin | N | | SHA-256 hex |
| request_method | VARCHAR(8) | N | | |
| request_path | VARCHAR(255) | N | | |
| response_code | SMALLINT | Y | NULL | set before COMMIT |
| response_body | JSON | Y | NULL | envelope stored |
| created_at | DATETIME(6) | N | now | |

UNIQUE `(actor_user_id, idempotency_key)`.

### 5.23 `event_outbox`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| event_id | CHAR(36) | N | | UNIQUE; becomes Mongo `_id` |
| event_type | VARCHAR(64) | N | | |
| payload | JSON | N | | redacted |
| correlation_id | CHAR(36) | N | | |
| aggregate_type | VARCHAR(32) | Y | NULL | |
| aggregate_id | CHAR(36) | Y | NULL | |
| created_at | DATETIME(6) | N | now | |
| published_at | DATETIME(6) | Y | NULL | worker |
| attempts | INT | N | 0 | |
| last_error | VARCHAR(500) | Y | NULL | |

INDEX `(published_at, created_at)` — worker `WHERE published_at IS NULL ORDER BY created_at`.  
Only `published_at` / `attempts` / `last_error` are updatable.

### 5.24 `risk_reviews`

| Column | Type | Null | Default | Notes |
|--------|------|------|---------|-------|
| id | CHAR(36) | N | | PK |
| rule_id | VARCHAR(64) | N | | explainable rule code |
| score | INT | N | | 0–100 |
| severity | VARCHAR(16) | N | | LOW\|MEDIUM\|HIGH |
| reason | VARCHAR(512) | N | | human text |
| status | VARCHAR(16) | N | `'OPEN'` | OPEN\|ACKNOWLEDGED\|DISMISSED\|ESCALATED |
| transaction_id | CHAR(36) | Y | NULL | |
| payment_id | CHAR(36) | Y | NULL | |
| customer_id | CHAR(36) | Y | NULL | |
| assigned_to_id | CHAR(36) | Y | NULL | |
| resolved_by_id | CHAR(36) | Y | NULL | |
| resolved_at | DATETIME(6) | Y | NULL | |
| created_at / updated_at | DATETIME(6) | N | now | |

Admin mutates **this** table only. Does not block money. Mongo `fraud_events` is the log.

### 5.25 `reconciliation_runs` / `reconciliation_mismatches`

Runs: `id`, `status` RUNNING\|CLEAN\|MISMATCH\|ERROR, `accounts_checked`, `mismatch_count`, `started_at`, `finished_at`, `created_at`.

Mismatches: `id`, `run_id`, `account_id`, `transaction_id`, `kind` (MISSING_LEDGER, UNPAIRED, AMOUNT, BALANCE_DRIFT, DUPLICATE), `expected_json`, `actual_json`, `created_at`.

Recon **never** UPDATEs `accounts.balance` or ledger.

### 5.26 Django cache (rate limits)

Not hand-authored long-term. Phase 3: `python manage.py createcachetable bankcore_cache`.  
Expected shape: `cache_key VARCHAR(255) PK`, `value LONGTEXT`, `expire INT UNSIGNED`.

Framework tables (`django_migrations`, `django_content_type`, `django_session` if admin) are created by Django and are out of scope for this catalog.

---

## 6. Normalization analysis

| Area | Form | Controlled denormalization |
|------|------|----------------------------|
| Users/roles/permissions | 3NF | — |
| Customer vs user contact | 3NF | email/phone not copied onto customers |
| Account type limits vs override | 3NF | limits on type; override table |
| `accounts.balance` | denormalized projection of ledger | required for `FOR UPDATE` speed; recon I2 |
| `payments.expires_at` vs `payment_requests.expires_at` | duplicate | keep both; writer sets together (collect path only) |
| `vpa` vs `vpa_normalized` | functional | avoids MySQL expression-index portability issues |
| Transaction header vs detail | 3NF subtype | extra tables required by the master prompt; engine-only writes |
| Inbox vs Mongo notification_events | two stores | different jobs (user read vs ops stream) |

We do **not** further normalize ledger into a separate journal header: `transactions` **is** the journal header.

---

## 7. Indexing strategy

Principles: unique constraints for correctness; composite indexes that match **left-prefix** of real queries; no index on low-selectivity `currency`.

| Query | Index |
|-------|-------|
| Login by email | `users.email` UNIQUE |
| Resolve VPA | `upi_ids.vpa_normalized` UNIQUE |
| Customer account list | `(accounts.customer_id, status)` |
| Daily debit SUM | `(transactions.source_account_id, posted_at)` |
| Unified history (as source or dest) | source+posted_at **and** dest+posted_at |
| Statement | `(ledger_entries.account_id, created_at)` |
| Idempotent retry | `(actor_user_id, idempotency_key)` UNIQUE |
| Collect expiry | `(payments.status, expires_at)` |
| Outbox poll | `(event_outbox.published_at, created_at)` |
| Unread inbox | `(notifications.user_id, created_at)` |
| Staff risk queue | `(risk_reviews.status, created_at)` |
| Refresh reuse | `refresh_tokens.jti_hash`, `(family_id)` |

Covering indexes are not required in v1.

---

## 8. Transaction strategy (MySQL)

1. One InnoDB transaction per money command (and per collect-create, which is not money but still ACID with idempotency).
2. Autocommit off for the engine path (`atomic()`).
3. Lock order: accounts by `id ASC`, then (if needed) the payment row by id.
4. Inserts: idempotency → balances → transaction header → detail → ledger (debit line then credit line) → payment CAS → inbox → outbox.
5. Ledger lines for **one account**: if an account appeared on both sides (forbidden by CHECK source ≠ dest) we would need ordered `balance_after`; v1 never double-posts one account in one tx.
6. `EXTERNAL_FUNDING` is locked like any other account (sorted with the customer account).
7. After `COMMIT`, HTTP returns. Worker publishes outbox. Mongo downtime does not fail the HTTP request.
8. Session: `time_zone = '+00:00'` for connections.

Deadlock: retry once at the engine boundary (same idempotency key so a retry is safe).

---

## 9. Reconciliation strategy

Command (later phase): `python manage.py reconcile`.

For each non-system and system account:

1. `computed = SUM(CASE direction WHEN 'CREDIT' THEN amount ELSE -amount END)` from `ledger_entries`.
2. Compare to `accounts.balance`. Drift → `BALANCE_DRIFT`.
3. Every `transactions` row must have exactly two ledger lines, opposite directions, equal amounts. Else `MISSING_LEDGER` / `UNPAIRED` / `AMOUNT`.
4. `UNIQUE (transaction_id, direction)` should make duplicates impossible; still flag `DUPLICATE` if found.
5. Persist a `reconciliation_runs` row + mismatch rows. Emit outbox `security_events`/`activity_logs`. **Do not fix.**

Opening balance is always `0`; I2 needs no opening table.

---

## 10. MongoDB collections

Database name: `bankcore_events`.  
`_id` = `event_id` (UUID string) so outbox publish is idempotent.

Shared envelope (all collections):

```json
{
  "_id": "uuid",
  "event_id": "uuid",
  "event_type": "string",
  "timestamp": "ISODate",
  "correlation_id": "uuid",
  "severity": "INFO|WARNING|ERROR|CRITICAL",
  "user_id": "uuid|null",
  "metadata": { }
}
```

**Forbidden in `metadata`:** password, raw JWT, refresh token, `Authorization` header, full KYC document, full card/PAN/Aadhaar.

### 10.1 `activity_logs`

Business actions: `CUSTOMER_CREATED`, `ACCOUNT_OPENED`, `UPI_ID_CREATED`, `TRANSFER_POSTED`, …  
TTL: **30 days**.  
Indexes: unique `event_id`; `timestamp`; `(user_id, timestamp)`; `correlation_id`; `(event_type, timestamp)`.

### 10.2 `security_events`

Auth and abuse: `LOGIN_SUCCESS`, `LOGIN_FAILURE`, `ACCOUNT_LOCKED`, `REFRESH_REUSE`, `FREEZE`, `PERMISSION_DENIED`.  
TTL: **30 days**.  
May include `ip`, `user_agent` (truncated). Lockout **decisions** still use MySQL.

### 10.3 `api_logs`

One document per HTTP request (sampled if needed later; v1: all non-health).  
Fields: `method`, `path`, `status_code`, `duration_ms`, `ip`, `user_id`. **No body** or body redacted to `{"redacted": true}`.  
TTL: **7 days**.

### 10.4 `fraud_events`

Rule-engine emissions after commit. `metadata.rule_id`, `score`, `reason`, `transaction_id`, `review_id` (MySQL `risk_reviews.id`).  
TTL: **30 days**. Not a workflow store.

### 10.5 `notification_events`

Ops copy of “we created an inbox row”. `metadata.notification_id`, `kind`.  
TTL: **30 days**. UI reads MySQL inbox, not this collection.

TTL implementation: `timestamp` field + `expireAfterSeconds`. Worker must insert `timestamp` as BSON Date.

---

## 11. Seed data (in `schema.sql`)

- Roles: `customer`, `employee`, `admin`
- Permissions: the 22 contract codes
- Role-permission map (customer vs employee vs admin)
- Account types: SAVINGS (daily 100000.00, max txn 50000.00), CURRENT (daily 500000.00, max txn 200000.00), SYSTEM (not customer_openable)
- One `EXTERNAL_FUNDING` account `000000000001`, `is_system=1`, `balance=0.00`
- No admin user in SQL (created from env on first boot in Phase 3/4)

---

## 12. Mapping to Django (Phase 3+, not now)

| Table | App / model (planned) | `Meta.db_table` |
|-------|------------------------|-----------------|
| users | identity.User | users |
| roles, permissions, … | identity | table names as-is |
| customers, kyc_records | customers | as-is |
| account_types, accounts, … | banking | as-is |
| transactions + details | transactions | as-is |
| payments, payment_requests | payments | as-is |
| ledger_entries, reconciliation_* | ledger | as-is |
| notifications | notifications | as-is |
| risk_reviews | risk | as-is |

PKs: `UUIDField(primary_key=True)`. Money: `DecimalField(max_digits=15, decimal_places=2)`.  
Do not use `django.contrib.auth.models.User`. Custom user, no `PermissionsMixin`.

---

## 13. Out of schema (explicit)

- `available_balance` column
- `daily_limit_usage`
- `qr_payloads`
- `PROCESSING` payment status
- Redis
- Chart of accounts / CLEARING / SUSPENSE
- Multi-currency
- Soft-delete of transactions/ledger
- Mongo as a source for balances or lockout

---

## 14. Verification checklist (for Phase 3 migrate)

- [ ] `SHOW CREATE TABLE` matches this catalog
- [ ] CHECKs exist on statuses, amounts, system account shape, customer balance ≥ 0
- [ ] Exactly one `is_system=1` account after seed
- [ ] Unique: email, account_number, vpa_normalized, transactions.reference, (actor, idempotency_key), (transaction_id, direction)
- [ ] No `available_balance` column
- [ ] Mongo collections created with TTL indexes; unique `event_id` / `_id`
- [ ] Application user has INSERT on ledger, UPDATE on accounts.balance, **no DELETE** on ledger/transactions (Phase 15 hardening; documented now)

---

**Phase 2 complete.** Next gated step: Phase 3 — project setup (repo, Docker, health). Still no banking logic. Confirm to proceed.

# Phase 1 — Architecture Review

**Role:** Principal Software Architect  
**Input:** [`DESIGN.md`](DESIGN.md) v0.1  
**Output:** this review → [`ARCHITECTURE_V2.md`](ARCHITECTURE_V2.md) → frozen [`ARCHITECTURE_CONTRACT.md`](ARCHITECTURE_CONTRACT.md)  
**Code:** none

The v0.1 design is a viable educational baseline. The core ideas are correct: one money writer, MySQL as financial truth, Mongo as events, no public balance PATCH, row locks in sorted order. It is **not** frozen as-is. The issues below would cause split-brain APIs, fake async payment states, dual cached balances, and FastAPI/Django footguns during implementation.

Severity: **Blocker** (must change before schema/code), **Major** (will leak bugs or duplicate work), **Minor** (clarity / scope).

---

## 1. Contradictions

| ID | Severity | Finding |
|----|----------|---------|
| X1 | Blocker | Engine transaction statuses are `POSTED` / `REJECTED` / `FAILED` (§12.4) but the pipeline inserts `SUCCESS` / `PROCESSING` (§12.3). Payment states reuse `SUCCESS`. Implementers will mix two vocabularies in one column. |
| X2 | Blocker | `available_balance` is a cached column (§2.3, §9) while v1 has **no holds** (§12.8). Freeze is an account **status**, not a balance. Two columns that must stay in sync will drift. |
| X3 | Blocker | Idempotency is “reserved” *before* `BEGIN` (§12.3) and also “unique insert as the first write” *inside* the transaction (§9.7). If the reservation commits without money, a crash returns an empty success. If it is inside the tx, the other text is wrong. |
| X4 | Major | Daily limits: “derived from today’s txs” vs a `daily_limit_usage` row (§9.7). Dual counters will disagree with the ledger. |
| X5 | Major | Role matrix: admin “No money PATCH” but staff **deposit** is a money write. Deposit is valid; the wording implies admins never move money. |
| X6 | Major | Refund actor is “payer/ops” (§5.5) but the role matrix does not grant refund. Reversal vs refund is named and then left unowned. |
| X7 | Major | Onboarding requires “verify email” (§5.1) but email verification is not a P0 requirement. Sequence diagram includes MPIN; open questions mark MPIN optional. Fake factors will be half-built. |
| X8 | Major | `INITIATED → FAILED` for validation errors: unclear whether a payment **row** is created. `PROCESSING → EXPIRED` is specified even though v1 posting is synchronous — that state is unreachable if we do not persist `PROCESSING`. |
| X9 | Minor | Self-pay is forbidden for UPI but own-account **transfer** is allowed. Not wrong, but the engine commands must not share the same “self” rule. |
| X10 | Minor | Pagination is “cursor or limit/offset”. Pick one. |

---

## 2. Unnecessary complexity

| ID | Severity | Finding |
|----|----------|---------|
| C1 | Major | `CLEARING` and `SUSPENSE` system accounts are introduced and then unused. A mini chart of accounts without a product need. |
| C2 | Major | `QrPayload` as a stored table. A signed, expiring payload is enough; persistence begins when a **payment** is created. |
| C3 | Major | Separate `reports` Django app for a handful of aggregations. Staff endpoints can query MySQL. |
| C4 | Major | Persisting `PROCESSING` (and often `REFUND_REQUESTED`) for a synchronous engine creates crash-window states we are not prepared to recover. |
| C5 | Minor | “RS256 later” and authorization holds in the same v1 document. Out of scope. |
| C6 | Minor | `deposits` / `withdrawals` / `transfers` as extra tables are required by the later schema prompt, but v0.1 does not say they are **detail rows of `transactions`**. If they can be written independently, we have three money writers. |

Wallet vs bank CoA is also over-specified: v0.1 lists CASH/CLEARING like IFRS while the posting rules are **wallet-direction** (debit = customer money out). That mix confuses interviews and code.

---

## 3. Duplicated responsibilities

| ID | Severity | Finding |
|----|----------|---------|
| D1 | Blocker | `LedgerService` is a sibling of `TransactionEngine`. If anything except the engine can post ledger lines, the “single writer” rule is already broken. |
| D2 | Major | Django `POST /transfers` and FastAPI `POST /payments` both move money. That is acceptable **only** if both call the same engine and **unified history** lives in `transactions`. v0.1 has two list APIs with no ownership rule. |
| D3 | Major | MySQL `notifications` vs Mongo `notification_events` vs outbox vs `EventLogger` — four names, one idea. Inbox vs event stream is not frozen. |
| D4 | Major | Error envelopes, pagination, JWT validation, and health checks would be reimplemented in DRF and FastAPI. |
| D5 | Minor | Health of MySQL/Mongo from both processes. Fine if they share one `health` helper; not if each invents probes. |

---

## 4. Security weaknesses

| ID | Severity | Finding |
|----|----------|---------|
| S1 | Blocker | Django Admin (`/admin/`) is allowed in the topology. If `Account` / `Transaction` / `LedgerEntry` are registered, staff can edit balances in the admin and **bypass the engine**. |
| S2 | Blocker | `GET /gateway/v1/vpa/{vpa}` enables VPA enumeration. “Limited public payee name” without mandatory auth + rate limit is an IDOR/enum bug. |
| S3 | Major | Rate limiting is named, not designed. No store. LocMem cache is wrong for multi-worker Gunicorn. Redis is **not** in the stack. Login brute force is partly covered by `login_attempts`; money and register are not. |
| S4 | Major | Refresh “family” reuse detection has no table field in the logical schema. |
| S5 | Major | MPIN/PIN-sim in the pay sequence is **fake 2FA** unless hashed, rate-limited, and lock-capable. Worse than omitting it. |
| S6 | Major | JWT may include `perms` in claims (§11.1) while the same section says load perms from DB. Stale admin revocation if perms are in the access token. |
| S7 | Major | Idempotency unique `(user_id, key)` without **body hash**. Same key + different amount must 409; that requires a stored hash. Staff deposit actor vs customer is unspecified. |
| S8 | Major | Three “stop this person” switches: user lockout, customer `SUSPENDED`, account `FROZEN`. Overlap not defined (can a suspended customer still refresh JWT?). |
| S9 | Minor | HS256 shared secret across processes is acceptable for this project; must be env-only and never logged. RS256 is not required. |
| S10 | Minor | Register mass-assignment of `role` / `is_staff` is implied as a risk but not listed as a test gate. |

---

## 5. Database design problems

| ID | Severity | Finding |
|----|----------|---------|
| B1 | Blocker | Soft-deleted users vs unique email: deactivating a user either blocks reregistration forever or requires a partial unique index. v0.1 says both “soft delete users” and “unique email”. |
| B2 | Major | `available_balance` denormalization with no holds (see X2). |
| B3 | Major | Ledger `balance_after` is optional. Statements and recon are harder; it should be required at insert. |
| B4 | Major | System accounts vs customer accounts share one table without a discriminator in the logical model (`is_system` / nullable customer). Risk of listing `EXTERNAL_FUNDING` in a customer dashboard. |
| B5 | Major | No `request_hash` / `response_body` on `idempotency_keys`. |
| B6 | Minor | ULID vs UUID for PKs is undecided. Django-native UUID PKs + separate human `reference` is enough. |
| B7 | Minor | `payment_reversals` as a first-class table can duplicate `transactions.type = REVERSAL`. Same pattern as C6. |

Phase 2 still owns column-level DDL. These are **shape** problems that Phase 2 must not re-open.

---

## 6. Scalability problems

v1 is a laptop Compose stack. The issues are “this will teach the wrong lesson,” not “we need Kafka.”

| ID | Severity | Finding |
|----|----------|---------|
| P1 | Major | Two processes calling `django.setup()` ⇒ two ORM pools + worker. MySQL `max_connections` is unspecified. Default compose will look “randomly broken” under pytest-xdist or a few Gunicorn workers. |
| P2 | Major | FastAPI is async by default; Django ORM is sync. Using ORM directly in `async def` **blocks the event loop** and can starve health checks. |
| P3 | Minor | Deriving daily limits by summing today’s txs **inside the locked account rows** is the right v1 choice (one source of truth). It must be indexed; a second counter table is the wrong scale fix. |
| P4 | Minor | Unbounded Mongo without TTL on `api_logs` will dwarf MySQL. TTL is mentioned; not frozen per collection. |

---

## 7. Transaction consistency problems

| ID | Severity | Finding |
|----|----------|---------|
| T1 | Blocker | Mongo must never join the money `COMMIT`. v0.1 says this and then blurs “EventLogger → Mongo” on the system diagram as if it were in-line. Outbox is the real design; the diagram undersells it. |
| T2 | Blocker | Persisted `PROCESSING` + process crash = payment stuck, money maybe posted. v1 has no recovery worker for that. |
| T3 | Major | Refund/reversal can drive the **payee** negative if we claw back after they spent. v0.1 forbids inconsistent balances but does not forbid negative customer balances. |
| T4 | Major | Limit check **before** lock is a TOCTOU. Precheck is OK for fast-fail; the authoritative check must run **after** `SELECT FOR UPDATE`. |
| T5 | Major | Inbox notification “inside the SQL tx” vs Mongo “after commit” is correct only if outbox is written in the same tx. v0.1 allows both interpretations. |
| T6 | Minor | I2 mentions “opening balance” without defining it (always 0). |

---

## 8. API boundary problems

| ID | Severity | Finding |
|----|----------|---------|
| A1 | Blocker | Customer UI must call two origins unless nginx is the **only** browser origin. v0.1 has nginx “later.” For Phase 3, if both servers are exposed on different ports, CORS and token handling double. |
| A2 | Major | Refund lives only on the gateway. Internal `TRANSFER` has no refund path (probably correct) but is not stated. |
| A3 | Major | `GET /gateway/v1/payments` vs `GET /api/v1/transactions` will show different subsets with no rule for the dashboard. |
| A4 | Major | `POST /qr/pay` vs `POST /payments` overlap. |
| A5 | Minor | `Idempotency-Key` “on all money POST” — freeze, KYC, beneficiary are not money; do not require the header there. |

---

## 9. Django / FastAPI responsibility conflicts

| ID | Severity | Finding |
|----|----------|---------|
| F1 | Blocker | Communication is “shared package + `django.setup()`” but not **how** requests use the ORM (sync vs async), how connections return to the pool, or who owns JWT verification code. |
| F2 | Major | FastAPI could grow a second Pydantic “domain” that mirrors models and eventually writes SQLAlchemy. The dependency rule `gateway → services → models` is right but not testable as written. |
| F3 | Major | Phase grouping: Phase 3 scaffolds FastAPI, Phase 7 builds UPI, Phase 10 “implements FastAPI.” That is three bites at the same module. Easy to invent a second engine in Phase 10. |
| F4 | Minor | Two OpenAPI surfaces are fine; they must not document contradictory payment states. |

The stack **must** keep both frameworks (prompt constraint). The failure mode is not “having FastAPI”; it is FastAPI becoming a second bank.

---

## 10. MySQL / MongoDB misuse

| ID | Severity | Finding |
|----|----------|---------|
| M1 | Blocker | Security decisions (lockout, idempotency, balances, payment status) must **not** be computed from Mongo. v0.1 is correct on money; it does not forbid counting `security_events` for lockout. |
| M2 | Major | `fraud_events` (Mongo) vs `risk_reviews` (MySQL) needs a single workflow owner. Score in both stores will diverge. |
| M3 | Major | API request logs in Mongo with full bodies will store passwords and JWTs unless redaction is a **gateway/web middleware contract**, not a hope. |
| M4 | Minor | Notification events in Mongo are not the customer inbox. If the UI reads Mongo, we used the wrong store. |

---

## What v0.1 got right (keep)

1. Modular monolith, not a microservice mesh.  
2. One `TransactionEngine` as the only balance writer.  
3. MySQL for financial/relational data; Mongo for append-mostly events.  
4. No public balance PATCH.  
5. `SELECT FOR UPDATE` in **ascending account id** order.  
6. Double-entry pair in the **same** SQL transaction as balance updates.  
7. Idempotent money POSTs; same key + different body → 409.  
8. Ledger insert-only; recon does not auto-fix.  
9. Object-level authorization, not role name alone.  
10. Honest simulation labeling.  
11. Shared Python domain rather than HTTP between Django and FastAPI.  
12. Credits allowed / debits blocked on frozen accounts.

---

## Review verdict

**Do not implement v0.1 as written.** Accept the product requirements (sections 1–6 of `DESIGN.md`) with the product deltas listed in Architecture V2. Replace sections 7–14 operationally with V2 + the Architecture Contract.

Highest-risk cluster: **FastAPI async + Django ORM**, **persisted PROCESSING**, **admin bypass**, **dual balance columns**, **idempotency outside the SQL transaction**.

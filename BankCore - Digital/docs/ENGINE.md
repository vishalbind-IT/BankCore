# Phase 6 — Transaction engine

**Simulation only.** This phase ships the only money writer plus deposit, withdrawal, and internal transfer. UPI send/collect/QR/refund/reversal call the same `TransactionEngine.execute` (see [`PAYMENTS.md`](PAYMENTS.md)).

## APIs

| Method | Path | Who | Idempotency-Key |
|--------|------|-----|-----------------|
| POST | `/api/v1/staff/accounts/{id}/deposit` | `banking.account.fund` | required |
| POST | `/api/v1/withdrawals` | owner | required |
| POST | `/api/v1/transfers` | owner | required |
| GET | `/api/v1/transactions` | own / staff | no |
| GET | `/api/v1/accounts/{id}/statement` | own / staff | no |
| POST/GET/DELETE | `/api/v1/beneficiaries` | owner | no |

Transfers to **your own** accounts do not need a beneficiary. Transfers to another customer require an active beneficiary that matches the destination.

## How classic bugs are prevented

| Bug | Control |
|-----|---------|
| Double spend / overdraft | `SELECT FOR UPDATE` on involved accounts **ordered by id**, then re-read balance before debit |
| Duplicate payment | Unique `(actor, Idempotency-Key)` insert **inside** the SQL transaction; same body replays; different body → `409 IDEMPOTENCY_CONFLICT` |
| Race / lost update | No unlocked read-modify-write of `accounts.balance`; engine is the only updater |
| Partial post | One `atomic()`: balances + `transactions` (`POSTED`) + detail + two ledger lines + outbox + inbox, or full rollback |
| Inconsistent ledger | Exactly one DEBIT and one CREDIT per tx (`UNIQUE (transaction, direction)`); `balance_after` stored; customer balance cannot go negative |
| Frozen debit | Status re-checked after lock; credits to frozen accounts still allowed |
| Daily limit TOCTOU | `SUM` of today's POSTED customer debits **after** locks |

Wallet convention: CREDIT increases `accounts.balance`, DEBIT decreases it. Deposit = Dr `EXTERNAL_FUNDING` + Cr customer.

Failed attempts insert **no** transaction row (rollback includes the idempotency reservation).

Outbox rows for posted txs are MySQL; the worker publishes them to Mongo after commit ([`EVENTS.md`](EVENTS.md)).

## Code review (transaction correctness)

- Single writer: `TransactionEngine.execute` is the only module that updates `Account.balance` or inserts `LedgerEntry`.
- Ledger `save()` / `QuerySet.update` refuse updates; `delete()` is forbidden. Recon is read-only (`docs/LEDGER.md`).
- Command types `UPI_*` / `REFUND` / `REVERSAL` post through this engine; payment CAS lives in the same SQL transaction (Phase 7).
- Concurrent withdrawal test: two 80 INR withdrawals on 100 INR → one POSTED, one `INSUFFICIENT_BALANCE`, remaining 20.00.

Not claimed: distributed lock manager, PSP timeouts, or authorization holds.

# Phase 8 — Double-entry ledger and reconciliation

**Simulation only.** This is wallet-direction double-entry inside one MySQL database, not a bank general ledger or a chart of accounts.

Phase 6 already **posts** the ledger. This phase adds read-only reconciliation, stronger immutability, and invariant tests.

## Relationship

| Concept | What it is in BankCore |
|---------|------------------------|
| **Account.balance** | Cached projection for `SELECT FOR UPDATE` and API reads. Not CRUD. |
| **Transaction** | Journal header: *why* money moved (`POSTED` only). |
| **Ledger entry** | One side of that journal (`DEBIT` or `CREDIT`) with `balance_after`. |
| **Journal** | The pair of ledger lines for one `transaction_id`. |
| **Reconciliation** | Proof that the projection still equals the journal. Detects; **never fixes**. |

Wallet convention: `CREDIT` increases `accounts.balance`, `DEBIT` decreases it.

Deposit: Dr `EXTERNAL_FUNDING`, Cr customer.  
Withdrawal: Dr customer, Cr `EXTERNAL_FUNDING`.  
Transfer / UPI / refund / reversal: Dr source, Cr destination.

`EXTERNAL_FUNDING` (`is_system=1`) may be negative. Customer balances must stay `>= 0`.

## Invariants

| ID | Rule | Who enforces |
|----|------|----------------|
| I1 | Per transaction, `sum(DEBIT) = sum(CREDIT)` (v1: exactly one of each, same amount) | Engine + `UNIQUE (transaction_id, direction)` + recon |
| I2 | `accounts.balance = sum(CREDIT) − sum(DEBIT)` for that account (opening is `0`) | Engine while holding row locks + recon |
| I3 | Ledger rows are insert-only: no UPDATE/DELETE in application code | ORM `save`/`delete`/`QuerySet.update`/`QuerySet.delete` raise; no Admin; no API |
| I4 | Every `POSTED` transaction has ledger lines; no ledger without a transaction | Engine same SQL tx + FK `RESTRICT` + recon `MISSING_LEDGER` |

The **only** writer of `accounts.balance` and `ledger_entries` remains `TransactionEngine.execute`.

## Reconciliation

```
python manage.py reconcile
python manage.py reconcile --strict   # exit 2 on MISMATCH
```

Staff (permission `reports.read`):

| Method | Path |
|--------|------|
| GET | `/api/v1/staff/reconciliation` |
| POST | `/api/v1/staff/reconciliation` (runs a scan) |
| GET | `/api/v1/staff/reconciliation/{id}` |

Mismatch kinds (frozen schema): `MISSING_LEDGER`, `UNPAIRED`, `AMOUNT`, `BALANCE_DRIFT`, `DUPLICATE`.

A run is stored on `reconciliation_runs` / `reconciliation_mismatches`. Mismatches enqueue `RECONCILIATION_MISMATCH` on the MySQL outbox (Mongo publish is Phase 9). **Balances and ledger lines are left as they are.**

## What recon will not do

- Rewrite `accounts.balance`
- Insert, update, or delete `ledger_entries`
- Reverse payments
- Freeze accounts

If I2 fails, an operator investigates the engine and the SQL log; they do not PATCH a balance.
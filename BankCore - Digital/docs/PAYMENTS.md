# Phase 7 — UPI-style payment layer

**Simulation only.** `{handle}@bankcore` is not an NPCI VPA. QR payloads never leave this process. No real money.

The payment layer **orchestrates** `TransactionEngine.execute`. It does not update `accounts.balance` or insert `ledger_entries`.

## Ownership

| Surface | Process |
|---------|---------|
| UPI-ID create / list / deactivate / primary | Django `/api/v1/upi-ids` |
| Send, collect, QR, VPA resolve, refund, payment list | FastAPI `/gateway/v1` |
| Staff reverse | Django `/api/v1/staff/payments/{id}/reverse` |

## Money POSTs (Idempotency-Key required)

| Method | Path | Command / effect |
|--------|------|------------------|
| POST | `/gateway/v1/payments` | `UPI_PAY` — VPA or `qr_payload` |
| POST | `/gateway/v1/collect` | `INITIATED` collect (no ledger) |
| POST | `/gateway/v1/collect/{id}/accept` | `UPI_COLLECT_FULFILL` |
| POST | `/gateway/v1/payments/{id}/refund` | `REFUND` |
| POST | `/api/v1/staff/payments/{id}/reverse` | `REVERSAL` |

## Payment states (persisted)

`INITIATED` · `SUCCESS` · `FAILED` · `EXPIRED` · `REFUND_REQUESTED` · `REFUNDED` · `REVERSED`

`PROCESSING` is **never stored**. Send/QR insert `payments` as `SUCCESS` in the same SQL transaction as the `POSTED` header. Failed sends insert **no** payment row.

Collect: `INITIATED` (no money) → accept `SUCCESS` (money) / reject `FAILED` / worker `EXPIRED`.

Refund: `SUCCESS` → `REFUNDED` if the original payee still has the funds; otherwise `SUCCESS` → `REFUND_REQUESTED` (no money, no negative customer balance). Retry from `REFUND_REQUESTED` posts the clawback when funds return.

Reversal: staff only, `SUCCESS` → `REVERSED`. Cannot reverse a refunded payment.

Transitions use CAS (`UPDATE … WHERE status=expected`). Illegal or double-accept → `409 INVALID_STATE_TRANSITION`.

## Other rules

- Self-pay (same customer) is forbidden on UPI send/collect/QR (`SELF_PAYMENT_FORBIDDEN`). Internal `TRANSFER` between own accounts remains allowed.
- VPA resolve is authenticated, rate-limited, masked name only, no account number. Missing and inactive VPAs both return `VPA_NOT_FOUND`.
- QR is HMAC-signed + expiry, not stored. Pay through `POST /payments` with `qr_payload`. There is no `/qr/pay`.
- Collect expiry: worker + `manage.py expire_payments` (`SELECT … FOR UPDATE SKIP LOCKED` on MySQL).
- Every payment JSON includes `"simulation": true`.

## How classic bugs are prevented

| Bug | Control |
|-----|---------|
| Second ledger in FastAPI | Gateway calls `TransactionEngine.execute` |
| Duplicate send | Idempotency `(actor, key)` inside the SQL tx |
| Double collect accept | CAS `INITIATED → SUCCESS` |
| Expired collect paid | Worker/CAS to `EXPIRED`; accept then 409 |
| Refund overdraft | Park `REFUND_REQUESTED`; customer `balance >= 0` |
| VPA enumeration | Auth + rate limit + no account number |
| Tampered QR | HMAC compare + embedded expiry |

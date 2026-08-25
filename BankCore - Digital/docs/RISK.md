# Phase 12 — Educational risk reviews

**Not a real fraud engine.** Rules are explainable if/then checks. They **never** freeze an account, reverse a payment, reject a transfer, or change KYC.

## Split of stores

| Store | Role |
|-------|------|
| MySQL `risk_reviews` | Staff workflow (`OPEN` → `ACKNOWLEDGED` / `DISMISSED` / `ESCALATED`) |
| Mongo `fraud_events` | Diary copy via outbox `FRAUD_FLAG` (TTL) |

Money already committed before rules run. If scoring throws, the HTTP money response is still success.

## Rules (thresholds in env)

| `rule_id` | What it looks at |
|-----------|------------------|
| `LARGE_AMOUNT` | Posted amount ≥ medium / high INR |
| `VELOCITY` | N customer-debit posts in M minutes on one source account |
| `FREQUENT_TRANSFERS` | N transfer/UPI posts in H hours for one customer |
| `FAILED_PAYMENTS` | N `FAILED` payment rows in M minutes |
| `AUTH_FAILURES` | N failed logins (or lockout already set by auth) |
| `BENEFICIARY_CHURN` | N beneficiaries added in M minutes |

Reasons include the counts and thresholds. Duplicate OPEN rows for the same rule+transaction are skipped.

## Staff APIs

| Method | Path |
|--------|------|
| GET | `/api/v1/staff/risk-reviews?status=OPEN` |
| GET | `/api/v1/staff/risk-reviews/{id}` |
| POST | `/api/v1/staff/risk-reviews/{id}/resolve` `{"status":"DISMISSED"}` |

Permission: `risk.review`. The staff HTML queue is `/staff/#/risk`.

Worker also runs `scan_recent` as a backup. `python manage.py evaluate_risk`.

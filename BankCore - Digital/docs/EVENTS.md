# Phase 9 — MongoDB event system

**Simulation only.** MongoDB is a **diary**, not a cashier. It does not store balances, ledger lines, payment status, lockout counters, or idempotency keys.

## How a money request is audited

```
LOGIN  →  event_outbox (LOGIN_SUCCESS)  →  worker  →  security_events
TRANSFER
  → MySQL: balances + transactions + ledger + inbox notifications + event_outbox
  → HTTP 201 (Mongo may be down)
  → worker publishes
       TX_TRANSFER            → activity_logs
       NOTIFICATION_CREATED   → notification_events
PAYMENT (UPI_PAY)
  → TX_UPI_PAY               → activity_logs
  → NOTIFICATION_CREATED     → notification_events
Suspicious rule (Phase 12 plumbing) → FRAUD_FLAG → fraud_events
  (rules never reverse money or freeze automatically)
```

HTTP APIs **never** insert into Mongo. They only insert `event_outbox` in MySQL (same SQL transaction as money when the event is part of posting). The worker is the only publisher.

## Collections (`bankcore_events`)

| Collection | TTL | Typical `event_type` |
|------------|-----|----------------------|
| `activity_logs` | 30 days | `USER_REGISTERED`, `ACCOUNT_OPENED`, `TX_*`, `UPI_ID_*`, `COLLECT_*`, `RECONCILIATION_*` |
| `security_events` | 30 days | `LOGIN_SUCCESS`, `LOGIN_FAILURE`, `ACCOUNT_LOCKED`, `REFRESH_REUSE`, `ACCOUNT_FROZEN` |
| `api_logs` | 7 days | `HTTP_REQUEST` (no body; `metadata.body = {"redacted": true}`) |
| `fraud_events` | 30 days | `FRAUD_FLAG` (workflow stays on MySQL `risk_reviews`) |
| `notification_events` | 30 days | `NOTIFICATION_CREATED` (UI reads MySQL inbox) |

Envelope (every document):

```json
{
  "_id": "<event_id>",
  "event_id": "<event_id>",
  "event_type": "TX_TRANSFER",
  "timestamp": "<BSON Date>",
  "correlation_id": "<uuid>",
  "severity": "INFO",
  "user_id": "<uuid or null>",
  "metadata": {},
  "simulation": true
}
```

`_id === event_id` so a worker retry is idempotent (`insert` + duplicate key = already published).

## Retention and indexes

TTL is a Mongo index on `timestamp` with `expireAfterSeconds` (7d api_logs, 30d others; override with `MONGO_TTL_*` env). Money history in MySQL is **not** expired.

Indexes (created by `docs/schema-mongo.js` and again by the worker on boot): unique `event_id`; TTL `timestamp`; `(user_id, timestamp)`; `correlation_id`; `(event_type, timestamp)`.

## Commands

```
python manage.py process_outbox
python manage.py process_outbox --limit 200
```

The compose `worker` process runs collect expiry **and** outbox drain on each heartbeat. Unpublished outbox age is logged when it exceeds 60 seconds.

## What this phase will not do

- Block a deposit/transfer/UPI pay because Mongo is down
- Read Mongo to authorize, lock, or CAS a payment
- Store passwords, raw JWTs, refresh tokens, or full government IDs in `metadata`

# Phase 5 — Customer, KYC, accounts

Simulation only. **No public balance write.** Deposits wait for the Phase 6 transaction engine.

## Customer flow

1. Register / login (Phase 4)
2. `PUT /api/v1/customers/profile`
3. `POST /api/v1/kyc` with `{document_type, document_ref}` — full ID is hashed, only last-4 stored
4. Staff `POST /api/v1/staff/kyc/{id}/approve`
5. `POST /api/v1/accounts` `{type: "SAVINGS"|"CURRENT"}` — balance always `"0.00"`

## Staff

| Action | Path |
|--------|------|
| List / get customers | `GET /api/v1/staff/customers` |
| Suspend / activate | `POST /api/v1/staff/customers/{id}/suspend\|activate` |
| KYC queue | `GET /api/v1/staff/kyc?status=SUBMITTED` |
| Freeze | `POST /api/v1/staff/accounts/{id}/freeze` `{"reason":"..."}` |
| Unfreeze | `POST /api/v1/staff/accounts/{id}/unfreeze` |
| Close (zero balance only) | `POST /api/v1/staff/accounts/{id}/close` |

`available_balance` is derived: `0.00` if frozen or customer not `ACTIVE`, else `balance`. There is no `available_balance` column.

`EXTERNAL_FUNDING` (`000000000001`) is never returned on customer list APIs.

Audit rows go to MySQL `event_outbox`; the worker publishes to Mongo (see [`EVENTS.md`](EVENTS.md)).

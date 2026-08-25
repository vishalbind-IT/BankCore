# Phase 11 — Customer and staff dashboards

**Simulation only.** Static HTML/CSS/vanilla JS served by nginx (`/` customer, `/staff/` console). Tokens are Bearer JWTs in `sessionStorage`, never cookies and never query strings.

The UI calls live `/api/v1` and `/gateway/v1` endpoints. It does not invent balances.

## Customer (`http://localhost:8080/`)

Register / login, profile, KYC, open account, UPI-style IDs, send (VPA), QR, collect accept/reject, internal transfer, withdraw, beneficiaries, unified history, inbox.

Onboarding is gated by the real APIs: profile → KYC `VERIFIED` → open account → deposit is staff-only.

## Staff (`http://localhost:8080/staff/`)

Employee or admin role required. Users, customers (suspend/activate), KYC approve/reject, accounts (simulated deposit / freeze / unfreeze), transactions, payment reverse, ledger reconciliation.

**Risk** is an honest Phase 12 placeholder (no auto-block). **Audit** points at MySQL money history plus Mongo diaries — this UI does not edit either.

## Security notes

- XSS: dynamic strings go through `escapeHtml`.
- Refresh is rotated via `POST /api/v1/auth/refresh` on 401.
- Money posts send a new `Idempotency-Key` (`crypto.randomUUID()`).
- No `localStorage` tokens (tab-scoped `sessionStorage` only).
- Simulation banner is always visible.

## Extra APIs added for the dashboards

| Method | Path |
|--------|------|
| GET | `/api/v1/notifications` |
| POST | `/api/v1/notifications/{id}/read` |
| GET | `/api/v1/staff/payments` |

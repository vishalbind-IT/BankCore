# BankCore Phase 4 — Authentication

Simulation only. Bearer JWT; no cookie session on `/api` or `/gateway`.

## Endpoints

| Method | Path | Auth |
|--------|------|------|
| POST | `/api/v1/auth/register` | no |
| POST | `/api/v1/auth/login` | no |
| POST | `/api/v1/auth/refresh` | refresh body |
| POST | `/api/v1/auth/logout` | refresh body |
| POST | `/api/v1/auth/password/change` | access |
| POST | `/api/v1/auth/password/reset` | no (token to **logs** only) |
| POST | `/api/v1/auth/password/reset/confirm` | no |
| GET/PATCH | `/api/v1/me` | access |
| GET | `/api/v1/users/{id}` | access; others require `identity.user.read` |
| GET | `/api/v1/staff/users` | `identity.user.read` |
| POST | `/api/v1/staff/users/{id}/roles` | `identity.role.manage` (admin) |
| GET | `/gateway/v1/me` | same access JWT |

Access token TTL: 15 minutes. Claims: `sub`, `jti`, `iat`, `exp`, `typ=access` only. Permissions are loaded from MySQL on each request. Refresh TTL: 7 days; rotation; reuse of a rotated token revokes the family.

## curl examples

Replace `ORIGIN` with `http://localhost:8080`.

```bash
ORIGIN=http://localhost:8080

curl -sS -X POST $ORIGIN/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","password":"CorrectHorse-Battery9"}'

curl -sS -X POST $ORIGIN/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","password":"CorrectHorse-Battery9"}'

# ACCESS and REFRESH from the JSON body
curl -sS $ORIGIN/api/v1/me -H "Authorization: Bearer $ACCESS"
curl -sS $ORIGIN/gateway/v1/me -H "Authorization: Bearer $ACCESS"

curl -sS -X POST $ORIGIN/api/v1/auth/refresh \
  -H 'Content-Type: application/json' \
  -d "{\"refresh_token\":\"$REFRESH\"}"

curl -sS -X POST $ORIGIN/api/v1/auth/logout \
  -H 'Content-Type: application/json' \
  -d "{\"refresh_token\":\"$REFRESH\"}"
```

Bootstrap admin (Compose env defaults):

```bash
curl -sS -X POST $ORIGIN/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@bankcore.local","password":"ChangeMe_Admin1!"}'
```

## Security review (Phase 4)

| Area | Control | Residual |
|------|---------|----------|
| Password hashing | Argon2id via Django hasher | — |
| Brute force | `login_attempts` + `locked_until` after 5 failures / 15 min; IP rate limit 10/15 min | Distributed attackers with many IPs |
| Mass assignment | Register/me serializers omit `role`, `is_staff`, `is_superuser`, `balance`; PATCH rejects those keys | — |
| Privilege escalation | RBAC permissions + extra admin check on role assign; employee cannot grant admin | Admin JWT theft |
| IDOR | Customer `GET /users/{id}` for another user → 404; staff list requires `identity.user.read` | Staff with that perm can read emails/phones |
| Token misuse | Refresh hashed `jti`; rotation; reuse revokes family; access has no perms claim | Stolen access valid until 15 min expiry (no denylist) |
| Logout | Revokes refresh family only, not in-flight access | 15 min window |
| Password reset | Hashed token, 1h expiry, logged not emailed | Log access = reset power in this simulation |
| FastAPI | Same `decode_access` + User row; sync ORM | — |
| Secrets | JWT secret from env / Django `SECRET_KEY` | HS256; one leaked secret forges tokens |

Not claimed: 100% secure, production IdP, email delivery, RS256.

Do not continue to the account module until Phase 4 is confirmed.

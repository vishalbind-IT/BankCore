# BankCore

**Digital Banking & UPI-Style Payment Platform** — a production-style **educational portfolio** project.

> **Simulation only.** This is not a real bank and not a real UPI network. It does not connect to NPCI, bank rails, card networks, or real-money settlement.

## Status

**Phase 12 — Educational risk reviews: complete.**  
Explainable flags on a staff queue. Rules never auto-block. **Security audit is Phase 13.**

Engine notes: [`docs/ENGINE.md`](docs/ENGINE.md) · Payments: [`docs/PAYMENTS.md`](docs/PAYMENTS.md) · Ledger: [`docs/LEDGER.md`](docs/LEDGER.md)

| Doc | Path |
|-----|------|
| Auth | [`docs/AUTH.md`](docs/AUTH.md) |
| Customers / accounts | [`docs/CUSTOMERS.md`](docs/CUSTOMERS.md) |
| Payments (UPI-style) | [`docs/PAYMENTS.md`](docs/PAYMENTS.md) |
| Ledger / recon | [`docs/LEDGER.md`](docs/LEDGER.md) |
| Events (Mongo) | [`docs/EVENTS.md`](docs/EVENTS.md) |
| Gateway (FastAPI) | [`docs/GATEWAY.md`](docs/GATEWAY.md) |
| Frontend | [`docs/FRONTEND.md`](docs/FRONTEND.md) |
| Risk | [`docs/RISK.md`](docs/RISK.md) |

| Artifact | Location |
|----------|----------|
| Product design | [`docs/DESIGN.md`](docs/DESIGN.md) |
| Architecture V2 + contract | [`docs/ARCHITECTURE_V2.md`](docs/ARCHITECTURE_V2.md), [`docs/ARCHITECTURE_CONTRACT.md`](docs/ARCHITECTURE_CONTRACT.md) |
| Schema | [`docs/schema.md`](docs/schema.md), [`docs/schema.sql`](docs/schema.sql) |

## Stack

- Python 3.12+, Django, Django REST Framework, FastAPI
- MySQL (system of record), MongoDB (events only)
- HTML5 / CSS3 / vanilla JavaScript
- Pytest, Docker Compose, nginx

## Layout

```
bankcore/          Django project (config, apps, domain, services, worker)
gateway/           FastAPI payment facade (OpenAPI under /gateway/v1/docs)
frontend/          Customer + staff placeholders
tests/
infra/nginx|mysql  Reverse proxy + DB init
docs/              Frozen design
```

Browser origin is nginx (`http://localhost:8080`): `/api/` → Django, `/gateway/` → FastAPI, `/` → customer UI.

## Commands

### Install (local venv)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

### Configure

Edit `.env`. Defaults match Docker Compose (`bankcore` / `bankcore`). Never commit `.env`.

### Migrate (needs MySQL unless you use test settings)

```powershell
cd bankcore
$env:DJANGO_SETTINGS_MODULE="config.settings.development"
python manage.py migrate
python manage.py createcachetable bankcore_cache
python manage.py createsuperuser
```

### Run Django

```powershell
cd bankcore
python manage.py runserver 0.0.0.0:8000
```

### Run FastAPI

```powershell
$env:PYTHONPATH=".;bankcore"
$env:DJANGO_SETTINGS_MODULE="config.settings.development"
uvicorn gateway.main:app --host 0.0.0.0 --port 8001
```

### Tests (SQLite in-memory — no Docker required)

```powershell
pytest
```

### Docker (preferred)

```powershell
docker compose up --build
```

Then:

| URL | What |
|-----|------|
| http://localhost:8080/ | Customer UI |
| http://localhost:8080/staff/ | Staff UI scaffold |
| http://localhost:8080/health/ | Django liveness |
| http://localhost:8080/health/ready/ | MySQL (+ Mongo degraded flag) |
| http://localhost:8080/api/v1/ | API root |
| http://localhost:8080/gateway/v1/health | FastAPI liveness |
| http://localhost:8080/api/docs/ | DRF OpenAPI |

Django (`web:8000`) and FastAPI (`gateway:8001`) stay on the Compose network. Use nginx `:8080` as the public origin.

### Test health endpoints (Docker up)

```powershell
curl http://localhost:8080/health/
curl http://localhost:8080/health/ready/
curl http://localhost:8080/api/v1/
curl http://localhost:8080/gateway/v1/health
curl http://localhost:8080/gateway/v1/health/ready
```

### Run Docker tests from host

```powershell
docker compose exec web python -m pytest /app/tests -q
```

(pytest is in requirements-dev; the image installs requirements.txt only. Use local `pytest` against SQLite, or install dev deps in a one-off container.)

## What Phase 3 does *not* include

JWT, RBAC, accounts, ledger, payments, or any balance writes. `TransactionEngine` does not exist yet.

## License / use

Personal educational project. Do not deploy this as a real payment system.

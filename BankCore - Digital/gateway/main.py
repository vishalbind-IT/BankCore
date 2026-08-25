"""BankCore payment-gateway facade (FastAPI).

Educational UPI-style simulation. Not a real UPI network.
Routers are thin: authz, validate, call shared services. Money goes through
TransactionEngine.execute — FastAPI is not a second ledger (contract 1.3 / 3.1).
All MySQL-touching routes are sync `def` (contract 2.4).
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from gateway.django_setup import ensure_django
from gateway.errors import register_exception_handlers
from gateway.routers import health as health_router
from gateway.routers import me as me_router
from gateway.routers import payments as payments_router

logger = logging.getLogger("bankcore.gateway")

DESCRIPTION = """
**Simulation only.** This is not NPCI UPI and not a real bank.

FastAPI owns the payment-facing surface (`/gateway/v1`). Django/DRF owns identity,
accounts, transfers, and staff. Both processes call the same Python
`TransactionEngine.execute`. They do **not** call each other over HTTP for money.
"""

OPENAPI_TAGS = [
    {
        "name": "health",
        "description": "Liveness/readiness. Mongo down does not make money APIs unready.",
    },
    {
        "name": "auth",
        "description": "Same access JWT as Django `/api/v1` (sub, jti, iat, exp, typ=access).",
    },
    {
        "name": "payments",
        "description": "UPI-style send/collect/QR/refund. Ledger posts only via TransactionEngine.",
    },
]


def _cors_origins() -> list[str]:
    raw = os.environ.get(
        "CORS_ALLOWED_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_django()
    yield


app = FastAPI(
    title="BankCore Payment Gateway",
    description=DESCRIPTION,
    version="v1",
    lifespan=lifespan,
    docs_url="/gateway/v1/docs",
    redoc_url="/gateway/v1/redoc",
    openapi_url="/gateway/v1/openapi.json",
    openapi_tags=OPENAPI_TAGS,
)

register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    request.state.correlation_id = cid
    ensure_django()
    from apps.common.request_context import set_correlation_id

    set_correlation_id(cid)
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = cid
    response.headers["X-BankCore-Simulation"] = "true"
    try:
        from asgiref.sync import sync_to_async
        from services.events import queue_api_log

        payload = getattr(request.state, "jwt_payload", None)
        user_id = payload.get("sub") if isinstance(payload, dict) else None
        client = request.client.host if request.client else None
        await sync_to_async(queue_api_log)(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=int((time.perf_counter() - started) * 1000),
            ip=client,
            user_id=user_id,
        )
    except Exception:
        logger.exception("gateway api outbox log failed")
    return response


def _openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=OPENAPI_TAGS,
    )
    schema["info"]["x-simulation"] = True
    schema["servers"] = [
        {"url": "http://localhost:8080", "description": "nginx origin (browser)"},
        {"url": "/", "description": "gateway process"},
    ]
    components = schema.setdefault("components", {})
    schemes = components.setdefault("securitySchemes", {})
    schemes["bearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": "Access JWT issued by Django POST /api/v1/auth/login. Not a UPI MPIN.",
    }
    app.openapi_schema = schema
    return schema


app.openapi = _openapi

app.include_router(health_router.router, prefix="/gateway/v1")
app.include_router(me_router.router, prefix="/gateway/v1")
app.include_router(payments_router.router, prefix="/gateway/v1")

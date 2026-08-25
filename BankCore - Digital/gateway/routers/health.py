from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from gateway.deps import django_connection
from gateway.schemas.common import GatewayIndexOut, HealthOut, ReadyOut

router = APIRouter(tags=["health"])


@router.get("", response_model=GatewayIndexOut, summary="Gateway index")
@router.get("/", response_model=GatewayIndexOut, include_in_schema=False)
def gateway_index(request: Request):
    return {
        "name": "BankCore Payment Gateway",
        "version": "v1",
        "simulation": True,
        "docs": "/gateway/v1/docs",
        "openapi": "/gateway/v1/openapi.json",
        "message": "Educational UPI-style payment simulation. Not a real UPI network.",
        "money_writer": "TransactionEngine.execute",
        "correlation_id": getattr(request.state, "correlation_id", None),
    }


@router.get("/health", response_model=HealthOut, summary="Liveness")
def liveness(request: Request):
    return {
        "status": "ok",
        "service": "gateway",
        "simulation": True,
        "correlation_id": getattr(request.state, "correlation_id", None),
    }


@router.get("/health/ready", response_model=ReadyOut, dependencies=[Depends(django_connection)], summary="Readiness (MySQL)")
def readiness(request: Request):
    from apps.common.health import _mongo_ok, _mysql_ok

    mysql_ok, mysql_status = _mysql_ok()
    mongo_ok, mongo_status = _mongo_ok()
    body = {
        "status": "ok" if mysql_ok else "unavailable",
        "service": "gateway",
        "simulation": True,
        "checks": {"mysql": mysql_status, "mongo": mongo_status},
        "django_setup": True,
        "correlation_id": getattr(request.state, "correlation_id", None),
    }
    return JSONResponse(body, status_code=200 if mysql_ok else 503)

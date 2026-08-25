from __future__ import annotations

import logging

from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

logger = logging.getLogger("bankcore.health")


def _mysql_ok() -> tuple[bool, str]:
    try:
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True, "ok"
    except Exception as exc:  # noqa: BLE001 — health must not raise
        logger.warning("mysql health failed: %s", exc)
        return False, "error"


def _mongo_ok() -> tuple[bool, str]:
    try:
        from services.mongo import ping

        return ping()
    except Exception as exc:  # noqa: BLE001
        logger.warning("mongo health degraded: %s", exc)
        return False, "degraded"


@require_GET
def liveness(request):
    return JsonResponse(
        {
            "status": "ok",
            "service": "web",
            "simulation": True,
            "correlation_id": getattr(request, "correlation_id", None),
        }
    )


@require_GET
def readiness(request):
    mysql_ok, mysql_status = _mysql_ok()
    mongo_ok, mongo_status = _mongo_ok()
    # Mongo must not fail money APIs; readiness is 503 only if MySQL is down.
    body = {
        "status": "ok" if mysql_ok else "unavailable",
        "service": "web",
        "simulation": True,
        "checks": {
            "mysql": mysql_status,
            "mongo": mongo_status,
        },
        "correlation_id": getattr(request, "correlation_id", None),
    }
    return JsonResponse(body, status=200 if mysql_ok else 503)

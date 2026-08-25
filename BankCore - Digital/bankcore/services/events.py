"""Outbox producer (MySQL) and worker publisher (Mongo).

Money HTTP paths only call queue_event. Mongo is written exclusively by
publish_outbox in the worker (contract 9.3).
"""
from __future__ import annotations

import logging
from datetime import timezone as dt_timezone
from typing import Any

from django.db import connection, transaction
from django.utils import timezone

from apps.common.fields import new_uuid
from apps.common.models import EventOutbox
from apps.common.request_context import get_correlation_id
from services.mongo import DuplicateEvent, MongoSink

logger = logging.getLogger("bankcore.events")

REDACT_KEYS = frozenset(
    {
        "password",
        "token",
        "jwt",
        "secret",
        "authorization",
        "refresh_token",
        "access_token",
        "document_ref",
        "reset_token",
        "raw_token",
        "mpin",
        "pan",
        "aadhaar",
    }
)

SECURITY_TYPES = frozenset(
    {
        "LOGIN_SUCCESS",
        "LOGIN_FAILURE",
        "ACCOUNT_LOCKED",
        "REFRESH_REUSE",
        "TOKEN_REUSE",
        "TOKEN_INVALID",
        "PERMISSION_DENIED",
        "ACCOUNT_FROZEN",
        "ACCOUNT_UNFROZEN",
        "PASSWORD_CHANGED",
        "PASSWORD_RESET_REQUESTED",
        "USER_DEACTIVATED",
    }
)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            lower = str(key).lower()
            if (
                lower in REDACT_KEYS
                or lower.endswith("_secret")
                or (lower.endswith("_token") and lower != "token_type")
            ):
                out[key] = "[redacted]"
            else:
                out[key] = redact(item)
        return out
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def collection_for(event_type: str) -> str:
    if event_type in {"HTTP_REQUEST", "API_LOG"} or event_type.startswith("API_"):
        return "api_logs"
    if event_type.startswith("NOTIFICATION"):
        return "notification_events"
    if event_type.startswith("FRAUD") or event_type.startswith("RISK_"):
        return "fraud_events"
    if (
        event_type in SECURITY_TYPES
        or event_type.startswith("LOGIN")
        or event_type.startswith("REFRESH")
    ):
        return "security_events"
    return "activity_logs"


def queue_event(
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    aggregate_type: str | None = None,
    aggregate_id: str | None = None,
    correlation_id: str | None = None,
    user_id: str | None = None,
    severity: str = "INFO",
) -> EventOutbox:
    cid = correlation_id or get_correlation_id() or new_uuid()
    safe = redact(dict(payload or {}))
    if user_id:
        safe.setdefault("user_id", user_id)
    safe.setdefault("severity", severity)
    return EventOutbox.objects.create(
        event_type=event_type[:64],
        payload=safe,
        correlation_id=cid[:36],
        aggregate_type=(aggregate_type[:32] if aggregate_type else None),
        aggregate_id=aggregate_id,
    )


def queue_api_log(
    *,
    method: str,
    path: str,
    status_code: int,
    duration_ms: int,
    ip: str | None = None,
    user_id: str | None = None,
) -> EventOutbox | None:
    if not _should_log_path(path):
        return None
    return queue_event(
        "HTTP_REQUEST",
        {
            "method": method,
            "path": path[:255],
            "status_code": int(status_code),
            "duration_ms": int(duration_ms),
            "ip": ip,
            "body": {"redacted": True},
        },
        user_id=user_id,
        severity="INFO",
        aggregate_type="http",
    )


def queue_fraud_event(
    *,
    rule_id: str,
    reason: str,
    score: int = 0,
    transaction_id: str | None = None,
    payment_id: str | None = None,
    review_id: str | None = None,
    user_id: str | None = None,
) -> EventOutbox:
    """Plumbing for Phase 12. Does not block, reverse, or freeze."""
    return queue_event(
        "FRAUD_FLAG",
        {
            "rule_id": rule_id,
            "score": int(score),
            "reason": reason[:512],
            "transaction_id": transaction_id,
            "payment_id": payment_id,
            "review_id": review_id,
        },
        user_id=user_id,
        severity="WARNING",
        aggregate_type="fraud",
        aggregate_id=review_id or transaction_id,
    )


def to_document(row: EventOutbox) -> dict[str, Any]:
    payload = dict(row.payload or {})
    user_id = payload.get("user_id") or payload.get("actor_user_id")
    severity = str(payload.get("severity") or "INFO")
    metadata = {
        k: v
        for k, v in payload.items()
        if k not in {"severity", "user_id"}
    }
    if row.aggregate_type:
        metadata.setdefault("aggregate_type", row.aggregate_type)
    if row.aggregate_id:
        metadata.setdefault("aggregate_id", row.aggregate_id)
    ts = row.created_at
    if timezone.is_naive(ts):
        ts = timezone.make_aware(ts, dt_timezone.utc)
    ts = ts.astimezone(dt_timezone.utc)
    return {
        "_id": str(row.event_id),
        "event_id": str(row.event_id),
        "event_type": row.event_type,
        "timestamp": ts,
        "correlation_id": row.correlation_id,
        "severity": severity,
        "user_id": str(user_id) if user_id else None,
        "metadata": metadata,
        "simulation": True,
    }


def publish_outbox(*, limit: int = 100, sink=None) -> int:
    """Ship unpublished outbox rows to Mongo. At-least-once; idempotent on event_id."""
    sink = sink or MongoSink()
    published = 0
    qs = EventOutbox.objects.filter(published_at__isnull=True).order_by("created_at")
    lock_kw: dict = {}
    if getattr(connection.features, "has_select_for_update_skip_locked", False):
        lock_kw["skip_locked"] = True
    with transaction.atomic():
        rows = list(qs.select_for_update(**lock_kw)[:limit])
        pks = [str(r.id) for r in rows]
    for pk in pks:
        if _publish_one(pk, sink):
            published += 1
    return published


def unpublished_age_seconds() -> float | None:
    oldest = (
        EventOutbox.objects.filter(published_at__isnull=True)
        .order_by("created_at")
        .only("created_at")
        .first()
    )
    if oldest is None:
        return None
    return max(0.0, (timezone.now() - oldest.created_at).total_seconds())


def _publish_one(pk: str, sink) -> bool:
    with transaction.atomic():
        row = (
            EventOutbox.objects.select_for_update()
            .filter(pk=pk, published_at__isnull=True)
            .first()
        )
        if row is None:
            return False
        try:
            sink.insert_event(collection_for(row.event_type), to_document(row))
            row.published_at = timezone.now()
            row.last_error = None
            row.attempts = row.attempts + 1
            row.save(update_fields=["published_at", "last_error", "attempts"])
            return True
        except DuplicateEvent:
            row.published_at = timezone.now()
            row.last_error = None
            row.attempts = row.attempts + 1
            row.save(update_fields=["published_at", "last_error", "attempts"])
            return True
        except Exception as exc:  # noqa: BLE001 — worker must keep draining
            logger.warning("outbox publish failed event_id=%s: %s", row.event_id, exc)
            row.attempts = row.attempts + 1
            row.last_error = str(exc)[:500]
            row.save(update_fields=["attempts", "last_error"])
            return False


def _should_log_path(path: str) -> bool:
    p = (path or "").lower()
    if "/health" in p:
        return False
    if p.startswith("/static") or p.startswith("/assets") or p.startswith("/admin"):
        return False
    return True


def ensure_event_indexes() -> None:
    from services.mongo import ensure_indexes

    ensure_indexes()

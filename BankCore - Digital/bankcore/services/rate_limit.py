"""MySQL/locmem cache rate limits. No Redis (contract 10.9)."""
from __future__ import annotations

from django.core.cache import cache

from domain.errors import DomainError, ErrorCode


def client_ip(request) -> str:
    return (
        request.META.get("HTTP_X_REAL_IP")
        or request.META.get("REMOTE_ADDR")
        or "0.0.0.0"
    )


def enforce_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    if limit <= 0:
        return
    # cache.add is a no-op if the key exists.
    cache.add(key, 0, window_seconds)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window_seconds)
        count = 1
    if count > limit:
        raise DomainError(
            ErrorCode.RATE_LIMITED,
            "Too many requests. Try again later.",
            details={"limit": limit, "window_seconds": window_seconds},
        )

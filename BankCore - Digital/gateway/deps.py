"""FastAPI dependencies. JWT uses the same decoder as Django (contract 1.4 / 10.2)."""
from __future__ import annotations

from collections.abc import Callable, Iterator

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from domain.errors import DomainError, ErrorCode

_bearer = HTTPBearer(auto_error=False, scheme_name="bearerAuth")


def django_connection() -> Iterator[None]:
    """Sync ORM hygiene for FastAPI `def` routes (contract 2.4)."""
    from django.db import close_old_connections

    close_old_connections()
    try:
        yield
    finally:
        close_old_connections()


def current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    _db=Depends(django_connection),
):
    if creds is None or creds.scheme.lower() != "bearer":
        raise DomainError(ErrorCode.UNAUTHENTICATED, "Authentication required.")
    from apps.identity.models import User
    from services.tokens import decode_access

    payload = decode_access(creds.credentials)
    try:
        user = User.objects.get(pk=payload["sub"])
    except User.DoesNotExist as exc:
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid token subject.") from exc
    if user.is_deactivated():
        raise DomainError(ErrorCode.TOKEN_INVALID, "User is inactive.")
    request.state.jwt_payload = payload
    return user


def require_permission(code: str) -> Callable:
    def _inner(user=Depends(current_user)):
        from services.rbac import has_permission

        if not has_permission(user, code):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        return user

    _inner.__name__ = f"require_{code.replace('.', '_')}"
    return _inner


def idempotency_key(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str:
    if not idempotency_key or not str(idempotency_key).strip():
        raise DomainError(ErrorCode.IDEMPOTENCY_KEY_REQUIRED, "Idempotency-Key header is required.")
    return str(idempotency_key).strip()

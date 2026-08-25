"""Canonical API error codes. HTTP mapping lives at the edges, not here."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ErrorCode:
    INTERNAL_ERROR = "INTERNAL_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    FORBIDDEN = "FORBIDDEN"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INSUFFICIENT_BALANCE = "INSUFFICIENT_BALANCE"
    ACCOUNT_FROZEN = "ACCOUNT_FROZEN"
    ACCOUNT_INVALID = "ACCOUNT_INVALID"
    CUSTOMER_SUSPENDED = "CUSTOMER_SUSPENDED"
    VPA_NOT_FOUND = "VPA_NOT_FOUND"
    SELF_PAYMENT_FORBIDDEN = "SELF_PAYMENT_FORBIDDEN"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    IDEMPOTENCY_KEY_REQUIRED = "IDEMPOTENCY_KEY_REQUIRED"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    TOKEN_INVALID = "TOKEN_INVALID"
    TOKEN_REUSE = "TOKEN_REUSE"
    RATE_LIMITED = "RATE_LIMITED"
    KYC_REQUIRED = "KYC_REQUIRED"
    PROFILE_REQUIRED = "PROFILE_REQUIRED"
    ACCOUNT_NOT_ZERO = "ACCOUNT_NOT_ZERO"


HTTP_BY_CODE: dict[str, int] = {
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.VALIDATION_ERROR: 400,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.SERVICE_UNAVAILABLE: 503,
    ErrorCode.INSUFFICIENT_BALANCE: 422,
    ErrorCode.ACCOUNT_FROZEN: 409,
    ErrorCode.ACCOUNT_INVALID: 409,
    ErrorCode.CUSTOMER_SUSPENDED: 403,
    ErrorCode.VPA_NOT_FOUND: 404,
    ErrorCode.SELF_PAYMENT_FORBIDDEN: 409,
    ErrorCode.IDEMPOTENCY_CONFLICT: 409,
    ErrorCode.IDEMPOTENCY_KEY_REQUIRED: 400,
    ErrorCode.LIMIT_EXCEEDED: 409,
    ErrorCode.INVALID_STATE_TRANSITION: 409,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.ACCOUNT_LOCKED: 403,
    ErrorCode.TOKEN_INVALID: 401,
    ErrorCode.TOKEN_REUSE: 401,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.KYC_REQUIRED: 409,
    ErrorCode.PROFILE_REQUIRED: 409,
    ErrorCode.ACCOUNT_NOT_ZERO: 409,
}


@dataclass
class DomainError(Exception):
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def http_status(self) -> int:
        return HTTP_BY_CODE.get(self.code, 500)


def error_envelope(
    *,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "correlation_id": correlation_id,
        }
    }

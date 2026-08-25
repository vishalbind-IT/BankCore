"""JWT issue/verify. Access claims are sub, jti, iat, exp, typ only (contract 10.2)."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from django.conf import settings

from domain.errors import DomainError, ErrorCode

ACCESS_TYP = "access"
REFRESH_TYP = "refresh"


def _secret() -> str:
    return getattr(settings, "JWT_SECRET", None) or settings.SECRET_KEY


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_jti(jti: str) -> str:
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def access_ttl() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", 15 * 60)))


def refresh_ttl() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "REFRESH_TOKEN_TTL_SECONDS", 7 * 24 * 3600)))


def encode_access(user_id: str) -> str:
    now = _now()
    payload = {
        "sub": str(user_id),
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + access_ttl()).timestamp()),
        "typ": ACCESS_TYP,
    }
    return jwt.encode(payload, _secret(), algorithm="HS256")


def encode_refresh(user_id: str, family_id: str, jti: str) -> str:
    now = _now()
    payload = {
        "sub": str(user_id),
        "jti": jti,
        "fam": family_id,
        "iat": int(now.timestamp()),
        "exp": int((now + refresh_ttl()).timestamp()),
        "typ": REFRESH_TYP,
    }
    return jwt.encode(payload, _secret(), algorithm="HS256")


def decode_token(token: str, expected_typ: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise DomainError(ErrorCode.TOKEN_INVALID, "Token expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid token.") from exc
    if payload.get("typ") != expected_typ:
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid token type.")
    if not payload.get("sub") or not payload.get("jti"):
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid token claims.")
    return payload


def decode_access(token: str) -> dict[str, Any]:
    return decode_token(token, ACCESS_TYP)


def decode_refresh(token: str) -> dict[str, Any]:
    payload = decode_token(token, REFRESH_TYP)
    if not payload.get("fam"):
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid token claims.")
    return payload

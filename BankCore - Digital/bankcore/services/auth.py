"""Registration, login, token rotation, lockout, password flows."""
from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone

from apps.identity.constants import ROLE_CUSTOMER
from apps.identity.models import (
    LoginAttempt,
    PasswordResetToken,
    RefreshToken,
    User,
)
from domain.errors import DomainError, ErrorCode
from services.events import queue_event
from services.rbac import assign_role, user_permission_codes, user_role_codes
from services.tokens import (
    encode_access,
    encode_refresh,
    hash_jti,
    refresh_ttl,
)

logger = logging.getLogger("bankcore.auth")


def _safe_risk_auth(user) -> None:
    try:
        from services.risk import evaluate_auth

        evaluate_auth(user)
    except Exception:
        logger.exception("risk evaluate_auth failed")


def _lockout_failures() -> int:
    return int(getattr(settings, "AUTH_LOCKOUT_FAILURES", 5))


def _lockout_minutes() -> int:
    return int(getattr(settings, "AUTH_LOCKOUT_MINUTES", 15))


def public_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "phone": user.phone,
        "roles": user_role_codes(user),
        "permissions": sorted(user_permission_codes(user)),
        "locked": user.is_locked(),
        "simulation": True,
    }


def issue_token_pair(user: User, *, family_id: str | None = None, ip=None, user_agent=None) -> dict:
    family = family_id or str(uuid.uuid4())
    refresh_jti = str(uuid.uuid4())
    access = encode_access(str(user.id))
    refresh = encode_refresh(str(user.id), family, refresh_jti)
    RefreshToken.objects.create(
        user=user,
        jti_hash=hash_jti(refresh_jti),
        family_id=family,
        expires_at=timezone.now() + refresh_ttl(),
        ip=ip,
        user_agent=(user_agent or "")[:255] or None,
    )
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "Bearer",
        "expires_in": int(getattr(settings, "ACCESS_TOKEN_TTL_SECONDS", 15 * 60)),
    }


def _validate_password(password: str, user=None) -> None:
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError as DjangoValidationError

    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "Password does not meet policy.",
            details={"errors": list(exc.messages)},
        ) from exc


def register_user(*, email: str, password: str, phone: str | None = None) -> User:
    email = email.lower().strip()
    if User.objects.filter(email=email).exists():
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Email is already registered.")
    if phone and User.objects.filter(phone=phone).exists():
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Phone is already registered.")
    _validate_password(password)
    with transaction.atomic():
        user = User.objects.create_user(email=email, password=password, phone=phone or None)
        assign_role(user, ROLE_CUSTOMER)
        queue_event(
            "USER_REGISTERED",
            {"email": email, "user_id": str(user.id)},
            user_id=str(user.id),
            aggregate_type="user",
            aggregate_id=str(user.id),
        )
    return user


def _record_attempt(*, user: User | None, email: str, ip: str | None, success: bool) -> None:
    LoginAttempt.objects.create(
        user=user,
        email_attempted=email.lower(),
        ip=ip,
        success=success,
    )


def _apply_lockout(user: User) -> None:
    window = timezone.now() - timedelta(minutes=_lockout_minutes())
    failures = LoginAttempt.objects.filter(
        user=user, success=False, created_at__gte=window
    ).count()
    if failures >= _lockout_failures():
        user.locked_until = timezone.now() + timedelta(minutes=_lockout_minutes())
        user.save(update_fields=["locked_until", "updated_at"])


def authenticate_user(*, email: str, password: str, ip: str | None = None) -> User:
    email = email.lower().strip()
    user = User.objects.filter(email=email).first()
    if user is None:
        _record_attempt(user=None, email=email, ip=ip, success=False)
        queue_event(
            "LOGIN_FAILURE",
            {"email": email, "ip": ip, "reason": "unknown_user"},
            severity="WARNING",
        )
        raise DomainError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")
    if user.is_deactivated():
        _record_attempt(user=user, email=email, ip=ip, success=False)
        queue_event(
            "LOGIN_FAILURE",
            {"email": email, "ip": ip, "reason": "deactivated"},
            user_id=str(user.id),
            severity="WARNING",
        )
        raise DomainError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")
    if user.is_locked():
        _record_attempt(user=user, email=email, ip=ip, success=False)
        queue_event(
            "ACCOUNT_LOCKED",
            {"email": email, "ip": ip, "locked_until": user.locked_until.isoformat() if user.locked_until else None},
            user_id=str(user.id),
            severity="WARNING",
        )
        _safe_risk_auth(user)
        raise DomainError(
            ErrorCode.ACCOUNT_LOCKED,
            "Account is locked after too many failed logins.",
            details={"locked_until": user.locked_until.isoformat() if user.locked_until else None},
        )
    if not check_password(password, user.password):
        _record_attempt(user=user, email=email, ip=ip, success=False)
        _apply_lockout(user)
        user.refresh_from_db(fields=["locked_until"])
        if user.is_locked():
            queue_event(
                "ACCOUNT_LOCKED",
                {"email": email, "ip": ip, "locked_until": user.locked_until.isoformat() if user.locked_until else None},
                user_id=str(user.id),
                severity="WARNING",
            )
            _safe_risk_auth(user)
            raise DomainError(
                ErrorCode.ACCOUNT_LOCKED,
                "Account is locked after too many failed logins.",
                details={"locked_until": user.locked_until.isoformat() if user.locked_until else None},
            )
        queue_event(
            "LOGIN_FAILURE",
            {"email": email, "ip": ip, "reason": "bad_password"},
            user_id=str(user.id),
            severity="WARNING",
        )
        _safe_risk_auth(user)
        raise DomainError(ErrorCode.INVALID_CREDENTIALS, "Invalid email or password.")
    _record_attempt(user=user, email=email, ip=ip, success=True)
    if user.locked_until:
        user.locked_until = None
        user.save(update_fields=["locked_until", "updated_at"])
    user.last_login = timezone.now()
    user.save(update_fields=["last_login", "updated_at"])
    queue_event(
        "LOGIN_SUCCESS",
        {"email": email, "ip": ip},
        user_id=str(user.id),
        aggregate_type="user",
        aggregate_id=str(user.id),
    )
    return user


def revoke_family(family_id: str) -> None:
    RefreshToken.objects.filter(family_id=family_id, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


def revoke_user_refresh_tokens(user: User) -> None:
    RefreshToken.objects.filter(user=user, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


def rotate_refresh(refresh_token: str, *, ip=None, user_agent=None) -> dict:
    from services.tokens import decode_refresh

    payload = decode_refresh(refresh_token)
    jti = payload["jti"]
    family_id = payload["fam"]
    user_id = payload["sub"]
    row = RefreshToken.objects.filter(jti_hash=hash_jti(jti)).select_related("user").first()
    if row is None:
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid refresh token.")
    if row.revoked_at is not None:
        revoke_family(family_id)
        queue_event(
            "REFRESH_REUSE",
            {"family_id": family_id, "user_id": user_id},
            user_id=str(user_id),
            severity="ERROR",
            aggregate_type="user",
            aggregate_id=str(user_id),
        )
        raise DomainError(ErrorCode.TOKEN_REUSE, "Refresh token reuse detected.")
    if row.expires_at <= timezone.now():
        raise DomainError(ErrorCode.TOKEN_INVALID, "Refresh token expired.")
    if str(row.user_id) != str(user_id):
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid refresh token.")
    if row.user.is_deactivated() or row.user.is_locked():
        revoke_family(family_id)
        raise DomainError(ErrorCode.TOKEN_INVALID, "Account cannot refresh tokens.")
    row.revoked_at = timezone.now()
    row.save(update_fields=["revoked_at"])
    return issue_token_pair(row.user, family_id=family_id, ip=ip, user_agent=user_agent)


def logout(*, refresh_token: str) -> None:
    from services.tokens import decode_refresh

    payload = decode_refresh(refresh_token)
    revoke_family(payload["fam"])


def change_password(user: User, *, current_password: str, new_password: str) -> None:
    if not check_password(current_password, user.password):
        raise DomainError(ErrorCode.INVALID_CREDENTIALS, "Current password is incorrect.")
    _validate_password(new_password, user=user)
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    revoke_user_refresh_tokens(user)
    queue_event(
        "PASSWORD_CHANGED",
        {"user_id": str(user.id)},
        user_id=str(user.id),
        severity="INFO",
        aggregate_type="user",
        aggregate_id=str(user.id),
    )


def request_password_reset(email: str) -> str | None:
    """Returns raw token for tests/logs only. API must not echo it."""
    email = email.lower().strip()
    user = User.objects.filter(email=email).first()
    if user is None or user.is_deactivated():
        return None
    raw = secrets.token_urlsafe(32)
    PasswordResetToken.objects.create(
        user=user,
        token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        expires_at=timezone.now() + timedelta(hours=1),
    )
    logger.info("password reset token issued (simulation, not emailed)", extra={"email": email})
    queue_event(
        "PASSWORD_RESET_REQUESTED",
        {"email": email, "user_id": str(user.id)},
        user_id=str(user.id),
        severity="INFO",
        aggregate_type="user",
        aggregate_id=str(user.id),
    )
    return raw


def confirm_password_reset(*, token: str, new_password: str) -> None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = PasswordResetToken.objects.select_related("user").filter(token_hash=digest).first()
    if row is None or row.used_at or row.expires_at <= timezone.now():
        raise DomainError(ErrorCode.TOKEN_INVALID, "Invalid or expired reset token.")
    _validate_password(new_password, user=row.user)
    row.user.set_password(new_password)
    row.user.save(update_fields=["password", "updated_at"])
    row.used_at = timezone.now()
    row.save(update_fields=["used_at"])
    revoke_user_refresh_tokens(row.user)

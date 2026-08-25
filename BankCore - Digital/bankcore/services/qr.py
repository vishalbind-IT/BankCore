"""HMAC-signed QR payloads. Stateless — nothing is stored (Architecture V2 CHG-16)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings

from apps.common.fields import new_uuid
from domain.errors import DomainError, ErrorCode
from domain.money import money, money_str
from services.upi import normalize_vpa, resolve_active_vpa


def _secret() -> str:
    return (
        getattr(settings, "QR_HMAC_SECRET", None)
        or getattr(settings, "JWT_SECRET", None)
        or settings.SECRET_KEY
    )


def _canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _sign(canonical: str) -> str:
    return hmac.new(_secret().encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _png_base64(text: str) -> str:
    import qrcode

    img = qrcode.make(text, box_size=4, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def generate_qr(
    *,
    actor,
    vpa: str,
    amount: str | None = None,
    expires_in_seconds: int | None = None,
) -> dict:
    row = resolve_active_vpa(vpa)
    if row.customer_id and row.customer.user_id != actor.id:
        raise DomainError(ErrorCode.FORBIDDEN, "Not the VPA owner.")
    ttl = int(expires_in_seconds or getattr(settings, "QR_TTL_SECONDS", 15 * 60))
    if ttl < 30 or ttl > 24 * 3600:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "QR expiry must be between 30 seconds and 24 hours.")
    now = datetime.now(dt_timezone.utc)
    exp = int((now + timedelta(seconds=ttl)).timestamp())
    body: dict = {
        "vpa": row.vpa_normalized,
        "exp": exp,
        "n": new_uuid(),
        "sim": True,
    }
    if amount is not None and str(amount).strip() != "":
        amt = money(amount)
        if amt <= 0:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Amount must be greater than zero.")
        body["amount"] = money_str(amt)
    sig = _sign(_canonical(body))
    signed = {**body, "sig": sig}
    payload_string = _canonical(signed)
    return {
        "payload": signed,
        "payload_string": payload_string,
        "png_base64": _png_base64(payload_string),
        "expires_at": datetime.fromtimestamp(exp, tz=dt_timezone.utc).isoformat(),
        "simulation": True,
    }


def verify_qr_payload(raw) -> dict:
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Invalid QR payload.") from exc
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Invalid QR payload.")
    sig = data.pop("sig", None)
    if not sig or not isinstance(sig, str):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "QR payload signature missing.")
    expected = _sign(_canonical(data))
    try:
        valid = hmac.compare_digest(expected, sig)
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "QR payload signature is invalid.")
    try:
        exp = int(data.get("exp"))
    except (TypeError, ValueError) as exc:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "QR payload expiry is invalid.") from exc
    now = int(datetime.now(dt_timezone.utc).timestamp())
    if exp < now:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "QR payload has expired.")
    if not data.get("sim"):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "QR payload is not a simulation ticket.")
    vpa = normalize_vpa(str(data.get("vpa") or ""))
    amount = data.get("amount")
    return {
        "vpa": vpa,
        "amount": money_str(money(amount)) if amount not in (None, "") else None,
        "exp": exp,
        "n": data.get("n"),
    }

"""UPI-style IDs. Simulation only — `@bankcore` is not an NPCI namespace."""
from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.banking.models import Account
from apps.identity.models import User
from apps.payments.models import UpiId
from domain.errors import DomainError, ErrorCode
from services.customers import require_customer
from services.events import queue_event

VPA_RE = re.compile(r"^[a-z0-9._-]{3,256}@bankcore$")
PSP_SUFFIX = "@bankcore"


def normalize_vpa(raw: str) -> str:
    s = (raw or "").strip().lower()
    if not s:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "UPI-style ID is required.")
    if "@" not in s:
        s = f"{s}{PSP_SUFFIX}"
    if not VPA_RE.fullmatch(s):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "Invalid UPI-style ID. Use 3–256 chars [a-z0-9._-] plus @bankcore.",
        )
    return s


def mask_display_name(full_name: str | None) -> str:
    token = (full_name or "").strip().split()
    if not token:
        return "***"
    first = token[0]
    if len(first) == 1:
        return f"{first}***"
    return f"{first[0]}***{first[-1]}"


def public_upi(row: UpiId) -> dict:
    return {
        "id": str(row.id),
        "vpa": row.vpa,
        "account_id": str(row.account_id),
        "is_primary": bool(row.is_primary),
        "status": row.status,
        "deactivated_at": row.deactivated_at.isoformat() if row.deactivated_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "simulation": True,
    }


def create_upi_id(
    user: User,
    *,
    account_id: str,
    handle: str | None = None,
    vpa: str | None = None,
    is_primary: bool = False,
) -> UpiId:
    customer = require_customer(user)
    if customer.status != "ACTIVE":
        raise DomainError(ErrorCode.CUSTOMER_SUSPENDED, "Customer is not active.")
    account = _own_account(customer, account_id)
    raw = vpa or handle
    if not raw:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Provide handle or vpa.")
    normalized = normalize_vpa(raw)
    make_primary = bool(is_primary) or not UpiId.objects.filter(
        account=account, status="ACTIVE", is_primary=True
    ).exists()
    try:
        with transaction.atomic():
            if make_primary:
                UpiId.objects.filter(account=account, is_primary=True).update(is_primary=False)
            row = UpiId.objects.create(
                customer=customer,
                account=account,
                vpa=normalized,
                vpa_normalized=normalized,
                is_primary=make_primary,
                status="ACTIVE",
            )
    except IntegrityError as exc:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR, "That UPI-style ID is already taken."
        ) from exc
    queue_event(
        "UPI_ID_CREATED",
        {"upi_id": str(row.id), "vpa": row.vpa_normalized, "account_id": str(account.id)},
        aggregate_type="upi_id",
        aggregate_id=str(row.id),
    )
    return row


def list_upi_ids(user: User) -> list[UpiId]:
    customer = require_customer(user)
    return list(customer.upi_ids.select_related("account").order_by("-is_primary", "-created_at"))


def get_upi_id(user: User, upi_id: str) -> UpiId:
    customer = require_customer(user)
    try:
        return customer.upi_ids.select_related("account").get(pk=upi_id)
    except UpiId.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc


def deactivate_upi_id(user: User, upi_id: str) -> UpiId:
    row = get_upi_id(user, upi_id)
    if row.status == "INACTIVE":
        return row
    row.status = "INACTIVE"
    row.is_primary = False
    row.deactivated_at = timezone.now()
    row.save(update_fields=["status", "is_primary", "deactivated_at", "updated_at"])
    other = (
        UpiId.objects.filter(account_id=row.account_id, status="ACTIVE")
        .order_by("created_at")
        .first()
    )
    if other and not UpiId.objects.filter(
        account_id=row.account_id, status="ACTIVE", is_primary=True
    ).exists():
        other.is_primary = True
        other.save(update_fields=["is_primary", "updated_at"])
    queue_event(
        "UPI_ID_DEACTIVATED",
        {"upi_id": str(row.id), "vpa": row.vpa_normalized},
        aggregate_type="upi_id",
        aggregate_id=str(row.id),
    )
    return row


def set_primary_upi_id(user: User, upi_id: str) -> UpiId:
    row = get_upi_id(user, upi_id)
    if row.status != "ACTIVE":
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Inactive UPI-style IDs cannot be primary.")
    with transaction.atomic():
        UpiId.objects.filter(account_id=row.account_id, is_primary=True).update(is_primary=False)
        row.is_primary = True
        row.save(update_fields=["is_primary", "updated_at"])
    return row


def resolve_active_vpa(vpa: str) -> UpiId:
    normalized = normalize_vpa(vpa)
    try:
        row = UpiId.objects.select_related("account", "account__customer", "customer").get(
            vpa_normalized=normalized
        )
    except UpiId.DoesNotExist as exc:
        raise DomainError(ErrorCode.VPA_NOT_FOUND, "UPI-style ID not found.") from exc
    if row.status != "ACTIVE" or row.deactivated_at:
        raise DomainError(ErrorCode.VPA_NOT_FOUND, "UPI-style ID not found.")
    account = row.account
    if account.status == "CLOSED" or account.is_system:
        raise DomainError(ErrorCode.VPA_NOT_FOUND, "UPI-style ID not found.")
    return row


def public_vpa_resolve(vpa: str) -> dict:
    row = resolve_active_vpa(vpa)
    name = row.customer.full_name if row.customer_id else None
    return {
        "vpa": row.vpa_normalized,
        "payee_name": mask_display_name(name),
        "simulation": True,
    }


def primary_vpa_for_account(account_id: str) -> str | None:
    row = (
        UpiId.objects.filter(account_id=account_id, status="ACTIVE")
        .order_by("-is_primary", "created_at")
        .first()
    )
    return row.vpa_normalized if row else None


def _own_account(customer, account_id: str) -> Account:
    try:
        account = Account.objects.select_related("customer").get(pk=account_id)
    except Account.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
    if account.is_system or account.customer_id != customer.id:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
    if account.status == "CLOSED":
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Account is closed.")
    return account

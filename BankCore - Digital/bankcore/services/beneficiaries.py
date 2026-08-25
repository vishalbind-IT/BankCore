from __future__ import annotations

from django.utils import timezone

from apps.banking.models import Account, Beneficiary
from apps.identity.models import User
from domain.errors import DomainError, ErrorCode
from services.customers import require_customer
from services.events import queue_event


def public_beneficiary(row: Beneficiary) -> dict:
    return {
        "id": str(row.id),
        "nickname": row.nickname,
        "account_number": row.account_number,
        "payee_account_id": str(row.payee_account_id) if row.payee_account_id else None,
        "status": row.status,
        "simulation": True,
    }


def add_beneficiary(user: User, *, nickname: str, account_number: str) -> Beneficiary:
    customer = require_customer(user)
    try:
        payee = Account.objects.select_related("customer").get(
            account_number=account_number, is_system=False, status="ACTIVE"
        )
    except Account.DoesNotExist as exc:
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Destination account not found.") from exc
    if payee.customer_id == customer.id:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Use an internal transfer for your own accounts.")
    row = Beneficiary.objects.create(
        customer=customer,
        nickname=nickname.strip()[:64],
        account_number=payee.account_number,
        payee_account=payee,
        status="ACTIVE",
    )
    queue_event(
        "BENEFICIARY_ADDED",
        {"beneficiary_id": str(row.id), "account_number": row.account_number},
        aggregate_type="beneficiary",
        aggregate_id=str(row.id),
    )
    try:
        from services.risk import evaluate_beneficiary

        evaluate_beneficiary(customer)
    except Exception:
        pass
    return row


def list_beneficiaries(user: User) -> list[Beneficiary]:
    customer = require_customer(user)
    return list(customer.beneficiaries.filter(status="ACTIVE").order_by("-created_at"))


def deactivate_beneficiary(user: User, beneficiary_id: str) -> None:
    customer = require_customer(user)
    try:
        row = Beneficiary.objects.get(pk=beneficiary_id, customer=customer)
    except Beneficiary.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
    row.status = "INACTIVE"
    row.deactivated_at = timezone.now()
    row.save(update_fields=["status", "deactivated_at", "updated_at"])

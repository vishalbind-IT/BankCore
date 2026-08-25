from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.banking.account_numbers import generate_account_number
from apps.banking.models import Account, AccountType
from apps.customers.models import Customer
from apps.identity.models import User
from domain.errors import DomainError, ErrorCode
from domain.money import ZERO, money_str
from services.customers import latest_verified, require_customer
from services.events import queue_event


def public_account(account: Account) -> dict:
    money = account.public_money()
    return {
        "id": str(account.id),
        "account_number": account.account_number,
        "type": account.account_type.code,
        "status": account.status,
        "is_system": account.is_system,
        "customer_id": str(account.customer_id) if account.customer_id else None,
        "balance": money["balance"],
        "available_balance": money["available_balance"],
        "currency": account.currency,
        "opened_at": account.opened_at.isoformat() if account.opened_at else None,
        "frozen_at": account.frozen_at.isoformat() if account.frozen_at else None,
        "freeze_reason": account.freeze_reason,
        "closed_at": account.closed_at.isoformat() if account.closed_at else None,
        "simulation": True,
    }


def public_account_type(row: AccountType) -> dict:
    return {
        "code": row.code,
        "name": row.name,
        "customer_openable": row.customer_openable,
        "daily_debit_limit": money_str(row.daily_debit_limit),
        "max_txn_amount": money_str(row.max_txn_amount),
        "currency": "INR",
    }


def open_account(user: User, type_code: str) -> Account:
    customer = require_customer(user)
    if customer.status != "ACTIVE":
        raise DomainError(ErrorCode.CUSTOMER_SUSPENDED, "Customer is not active.")
    if latest_verified(customer) is None:
        raise DomainError(ErrorCode.KYC_REQUIRED, "Verified KYC is required to open an account.")
    try:
        account_type = AccountType.objects.get(code=type_code.upper())
    except AccountType.DoesNotExist as exc:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Unknown account type.") from exc
    if not account_type.customer_openable:
        raise DomainError(ErrorCode.FORBIDDEN, "This account type cannot be opened by customers.")
    last_error = None
    for _ in range(8):
        number = generate_account_number()
        try:
            with transaction.atomic():
                account = Account.objects.create(
                    customer=customer,
                    account_type=account_type,
                    account_number=number,
                    is_system=False,
                    status="ACTIVE",
                    balance=ZERO,
                    currency="INR",
                )
                queue_event(
                    "ACCOUNT_OPENED",
                    {
                        "account_id": str(account.id),
                        "account_number": account.account_number,
                        "customer_id": str(customer.id),
                        "type": account_type.code,
                    },
                    aggregate_type="account",
                    aggregate_id=str(account.id),
                )
                return account
        except IntegrityError as exc:
            last_error = exc
            continue
    raise DomainError(ErrorCode.INTERNAL_ERROR, "Could not allocate account number.") from last_error


def freeze_account(account: Account, *, actor: User, reason: str) -> Account:
    if account.is_system:
        raise DomainError(ErrorCode.FORBIDDEN, "System accounts cannot be frozen.")
    if account.status == "CLOSED":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Closed accounts cannot be frozen.")
    if account.status == "FROZEN":
        return account
    if not reason or not reason.strip():
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Freeze reason is required.")
    account.status = "FROZEN"
    account.frozen_at = timezone.now()
    account.frozen_by = actor
    account.freeze_reason = reason.strip()[:255]
    account.save()
    queue_event(
        "ACCOUNT_FROZEN",
        {
            "account_id": str(account.id),
            "actor_user_id": str(actor.id),
            "reason": account.freeze_reason,
        },
        aggregate_type="account",
        aggregate_id=str(account.id),
    )
    return account


def unfreeze_account(account: Account, *, actor: User) -> Account:
    if account.status != "FROZEN":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Only frozen accounts can be unfrozen.")
    account.status = "ACTIVE"
    account.frozen_at = None
    account.frozen_by = None
    account.freeze_reason = None
    account.save()
    queue_event(
        "ACCOUNT_UNFROZEN",
        {"account_id": str(account.id), "actor_user_id": str(actor.id)},
        aggregate_type="account",
        aggregate_id=str(account.id),
    )
    return account


def close_account(account: Account, *, actor: User) -> Account:
    if account.is_system:
        raise DomainError(ErrorCode.FORBIDDEN, "System accounts cannot be closed.")
    if account.status == "CLOSED":
        return account
    if account.balance != ZERO:
        raise DomainError(
            ErrorCode.ACCOUNT_NOT_ZERO,
            "Account can only be closed with a zero balance.",
            details={"balance": money_str(account.balance)},
        )
    account.status = "CLOSED"
    account.closed_at = timezone.now()
    account.closed_by = actor
    account.save()
    queue_event(
        "ACCOUNT_CLOSED",
        {"account_id": str(account.id), "actor_user_id": str(actor.id)},
        aggregate_type="account",
        aggregate_id=str(account.id),
    )
    return account


def visible_accounts_for(user: User, *, staff: bool) -> list[Account]:
    qs = Account.objects.select_related("account_type", "customer").filter(is_system=False)
    if not staff:
        customer = require_customer(user)
        qs = qs.filter(customer=customer)
    return list(qs.order_by("-opened_at"))

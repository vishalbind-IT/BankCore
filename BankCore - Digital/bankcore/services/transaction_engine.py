"""Single money writer. Ledger posting is private to this module (contract 3.1 / CHG-03)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.common.fields import new_uuid
from apps.common.request_context import get_correlation_id
from apps.banking.models import Account, Beneficiary, TransactionLimit
from apps.banking.seed import SYSTEM_ACCOUNT_ID
from apps.identity.models import User
from apps.ledger.models import LedgerEntry
from apps.notifications.models import Notification
from apps.payments.models import Payment, PaymentRequest, PaymentReversal, cas_status
from apps.transactions.models import Deposit, IdempotencyKey, Transaction, Transfer, Withdrawal
from domain.errors import DomainError, ErrorCode
from domain.ids import transaction_reference
from domain.money import ZERO, money, money_str
from services.events import queue_event

DEBIT = "DEBIT"
CREDIT = "CREDIT"

CUSTOMER_DEBIT_TYPES = frozenset(
    {"WITHDRAWAL", "TRANSFER", "UPI_PAY", "UPI_COLLECT_FULFILL", "REFUND", "REVERSAL"}
)


def canonical_hash(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass
class MoneyCommand:
    type: str
    amount: Decimal
    actor: User
    idempotency_key: str
    request_hash: str
    request_path: str
    request_method: str = "POST"
    currency: str = "INR"
    source_account_id: str | None = None
    destination_account_id: str | None = None
    note: str | None = None
    remark: str | None = None
    beneficiary_id: str | None = None
    related_transaction_id: str | None = None
    payment_id: str | None = None
    payment_kind: str | None = None
    payment_channel: str | None = None
    payer_vpa_normalized: str | None = None
    payee_vpa_normalized: str | None = None
    cas_from: str | None = None
    cas_to: str | None = None
    reversal_reason: str | None = None
    original_payment_id: str | None = None
    original_transaction_id: str | None = None
    refund_requested_if_insufficient: bool = False


def _public_tx(tx: Transaction) -> dict:
    return {
        "id": str(tx.id),
        "reference": tx.reference,
        "type": tx.type,
        "status": tx.status,
        "amount": money_str(tx.amount),
        "currency": tx.currency,
        "source_account_id": str(tx.source_account_id),
        "destination_account_id": str(tx.destination_account_id),
        "note": tx.note,
        "posted_at": tx.posted_at.isoformat() if tx.posted_at else None,
        "simulation": True,
    }


class TransactionEngine:
    """The only caller of Account.balance updates and LedgerEntry inserts."""

    @staticmethod
    def execute(command: MoneyCommand) -> dict:
        amount = money(command.amount)
        if amount <= ZERO:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Amount must be greater than zero.")
        if command.currency != "INR":
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Only INR is supported.")
        if not command.idempotency_key:
            raise DomainError(ErrorCode.IDEMPOTENCY_KEY_REQUIRED, "Idempotency-Key header is required.")

        debit_id, credit_id = _resolve_legs(command)

        posted_tx_id = None
        posted_payment_id = None
        with transaction.atomic():
            replay = reserve_idempotency(
                actor=command.actor,
                idempotency_key=command.idempotency_key,
                request_hash=command.request_hash,
                request_path=command.request_path,
                request_method=command.request_method,
            )
            if replay is not None:
                return replay

            locked = _lock_accounts([debit_id, credit_id])
            debit_acc = locked[debit_id]
            credit_acc = locked[credit_id]

            parked = _maybe_park_refund(command, debit_acc, amount)
            if parked is not None:
                return parked

            _validate_post_lock(command, debit_acc, credit_acc, amount)
            _apply_balances(debit_acc, credit_acc, amount)

            tx = _insert_header(command, debit_acc, credit_acc, amount)
            _insert_detail(command, tx, debit_acc, credit_acc)
            _insert_ledger(tx, debit_acc, credit_acc, amount)
            payment = _apply_payment(command, tx, debit_acc, credit_acc)
            _notify_and_audit(command, tx, debit_acc, credit_acc, payment=payment)

            body = payment.public_dict(reference=tx.reference) if payment is not None else _public_tx(tx)
            IdempotencyKey.objects.filter(
                actor=command.actor, idempotency_key=command.idempotency_key
            ).update(response_code=201, response_body=body)
            posted_tx_id = str(tx.id)
            posted_payment_id = str(payment.id) if payment is not None else None
            result = {"status": 201, "body": body}

        from services.risk import safe_evaluate_posted

        safe_evaluate_posted(posted_tx_id, posted_payment_id)
        return result


def _resolve_legs(command: MoneyCommand) -> tuple[str, str]:
    if command.type == "DEPOSIT":
        if not command.destination_account_id:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Deposit requires a destination account.")
        return SYSTEM_ACCOUNT_ID, str(command.destination_account_id)
    if command.type == "WITHDRAWAL":
        if not command.source_account_id:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Withdrawal requires a source account.")
        return str(command.source_account_id), SYSTEM_ACCOUNT_ID
    if command.type in {
        "TRANSFER",
        "UPI_PAY",
        "UPI_COLLECT_FULFILL",
        "REFUND",
        "REVERSAL",
    }:
        if not command.source_account_id or not command.destination_account_id:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Both accounts are required.")
        if command.source_account_id == command.destination_account_id:
            raise DomainError(ErrorCode.SELF_PAYMENT_FORBIDDEN, "Source and destination must differ.")
        return str(command.source_account_id), str(command.destination_account_id)
    raise DomainError(ErrorCode.VALIDATION_ERROR, "Unknown transaction type.")


def _replay_if_present(command: MoneyCommand) -> dict | None:
    existing = (
        IdempotencyKey.objects.select_for_update()
        .filter(actor=command.actor, idempotency_key=command.idempotency_key)
        .first()
    )
    if existing is None:
        return None
    if existing.request_hash != command.request_hash:
        raise DomainError(
            ErrorCode.IDEMPOTENCY_CONFLICT,
            "Idempotency-Key was reused with a different body.",
        )
    if existing.response_code is None or existing.response_body is None:
        raise DomainError(ErrorCode.INTERNAL_ERROR, "Prior attempt did not finish.")
    return {"status": int(existing.response_code), "body": existing.response_body}


def reserve_idempotency(
    *,
    actor: User,
    idempotency_key: str,
    request_hash: str,
    request_path: str,
    request_method: str = "POST",
) -> dict | None:
    stub = MoneyCommand(
        type="TRANSFER",
        amount=money("1.00"),
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        request_path=request_path,
        request_method=request_method,
        source_account_id="x",
        destination_account_id="y",
    )
    replay = _replay_if_present(stub)
    if replay is not None:
        return replay
    try:
        with transaction.atomic():
            IdempotencyKey.objects.create(
                actor=actor,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                request_method=request_method[:8],
                request_path=request_path[:255],
            )
        return None
    except IntegrityError:
        replay = _replay_if_present(stub)
        if replay is None:
            raise DomainError(ErrorCode.INTERNAL_ERROR, "Idempotency race unresolved.")
        return replay


def _lock_accounts(ids: list[str]) -> dict[str, Account]:
    unique = sorted(set(ids))
    rows = list(
        Account.objects.select_for_update()
        .select_related("customer", "account_type", "limit_override")
        .filter(id__in=unique)
        .order_by("id")
    )
    if len(rows) != len(unique):
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Account not found.")
    return {str(row.id): row for row in rows}


def _validate_post_lock(
    command: MoneyCommand, debit: Account, credit: Account, amount: Decimal
) -> None:
    _assert_account_postable(debit, role="debit")
    _assert_account_postable(credit, role="credit")

    if command.type == "DEPOSIT":
        if credit.is_system:
            raise DomainError(ErrorCode.FORBIDDEN, "Cannot deposit to a system account.")
        _assert_customer_active(credit)
    elif command.type == "WITHDRAWAL":
        _assert_owns(command.actor, debit)
        _assert_customer_active(debit)
        _assert_unfrozen_for_debit(debit)
        _assert_funds(debit, amount)
        _assert_limits(debit, amount)
    elif command.type == "TRANSFER":
        _assert_owns(command.actor, debit)
        _assert_customer_active(debit)
        _assert_customer_active(credit)
        _assert_unfrozen_for_debit(debit)
        _assert_funds(debit, amount)
        _assert_limits(debit, amount)
        _assert_transfer_counterparty(command, debit, credit)
    elif command.type in {"UPI_PAY", "UPI_COLLECT_FULFILL"}:
        _assert_owns(command.actor, debit)
        _assert_customer_active(debit)
        _assert_customer_active(credit)
        _assert_unfrozen_for_debit(debit)
        _assert_funds(debit, amount)
        _assert_limits(debit, amount)
        if debit.customer_id and credit.customer_id and debit.customer_id == credit.customer_id:
            raise DomainError(ErrorCode.SELF_PAYMENT_FORBIDDEN, "Self-payment is forbidden.")
    elif command.type in {"REFUND", "REVERSAL"}:
        _assert_unfrozen_for_debit(debit)
        _assert_customer_active(debit)
        _assert_customer_active(credit)
        _assert_funds(debit, amount)
        _assert_limits(debit, amount)
    else:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Unknown transaction type.")


def _assert_account_postable(account: Account, *, role: str) -> None:
    if account.status == "CLOSED":
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Account is closed.")
    if account.currency != "INR":
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Unsupported account currency.")
    if role == "debit" and account.status == "FROZEN" and not account.is_system:
        raise DomainError(ErrorCode.ACCOUNT_FROZEN, "Account is frozen.")
    if role == "credit" and account.status == "FROZEN":
        return  # credits to frozen accounts are allowed


def _assert_customer_active(account: Account) -> None:
    if account.is_system:
        return
    customer = account.customer
    if customer is None or customer.status != "ACTIVE":
        raise DomainError(ErrorCode.CUSTOMER_SUSPENDED, "Customer is not active.")


def _assert_owns(actor: User, account: Account) -> None:
    if account.is_system:
        raise DomainError(ErrorCode.FORBIDDEN, "Cannot debit a system account directly.")
    if account.customer is None or account.customer.user_id != actor.id:
        raise DomainError(ErrorCode.FORBIDDEN, "Not the account owner.")


def _assert_unfrozen_for_debit(account: Account) -> None:
    if account.status == "FROZEN":
        raise DomainError(ErrorCode.ACCOUNT_FROZEN, "Account is frozen.")


def _assert_funds(account: Account, amount: Decimal) -> None:
    if money(account.balance) < amount:
        raise DomainError(
            ErrorCode.INSUFFICIENT_BALANCE,
            "Available balance is insufficient.",
            details={
                "available": money_str(account.balance),
                "requested": money_str(amount),
            },
        )


def _assert_limits(account: Account, amount: Decimal) -> None:
    daily, max_txn = _limits_for(account)
    if amount > max_txn:
        raise DomainError(
            ErrorCode.LIMIT_EXCEEDED,
            "Amount exceeds per-transaction limit.",
            details={"max_txn_amount": money_str(max_txn)},
        )
    start = timezone.now().astimezone(dt_timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    used = Transaction.objects.filter(
        source_account=account,
        type__in=CUSTOMER_DEBIT_TYPES,
        posted_at__gte=start,
    ).aggregate(total=Sum("amount"))["total"] or ZERO
    if money(used) + amount > daily:
        raise DomainError(
            ErrorCode.LIMIT_EXCEEDED,
            "Daily debit limit exceeded.",
            details={
                "daily_debit_limit": money_str(daily),
                "used_today": money_str(used),
            },
        )


def _limits_for(account: Account) -> tuple[Decimal, Decimal]:
    try:
        override = account.limit_override
    except TransactionLimit.DoesNotExist:
        override = None
    if override:
        return money(override.daily_debit_limit), money(override.max_txn_amount)
    at = account.account_type
    return money(at.daily_debit_limit), money(at.max_txn_amount)


def _assert_transfer_counterparty(command: MoneyCommand, debit: Account, credit: Account) -> None:
    same_owner = (
        debit.customer_id
        and credit.customer_id
        and debit.customer_id == credit.customer_id
    )
    if same_owner:
        return
    if credit.is_system:
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Invalid destination account.")
    if not command.beneficiary_id:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "A beneficiary is required to transfer to another customer.",
        )
    try:
        ben = Beneficiary.objects.get(pk=command.beneficiary_id, customer_id=debit.customer_id)
    except Beneficiary.DoesNotExist as exc:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Invalid beneficiary.") from exc
    if ben.status != "ACTIVE" or ben.deactivated_at:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Beneficiary is not active.")
    if ben.payee_account_id and str(ben.payee_account_id) != str(credit.id):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Beneficiary does not match destination.")
    if ben.account_number and ben.account_number != credit.account_number:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Beneficiary does not match destination.")


def _apply_balances(debit: Account, credit: Account, amount: Decimal) -> None:
    debit.balance = money(debit.balance) - amount
    credit.balance = money(credit.balance) + amount
    if not debit.is_system and debit.balance < ZERO:
        raise DomainError(ErrorCode.INSUFFICIENT_BALANCE, "Available balance is insufficient.")
    debit.save(update_fields=["balance", "updated_at"])
    credit.save(update_fields=["balance", "updated_at"])


def _insert_header(
    command: MoneyCommand, debit: Account, credit: Account, amount: Decimal
) -> Transaction:
    last_exc = None
    for _ in range(6):
        try:
            return Transaction.objects.create(
                reference=transaction_reference(),
                type=command.type,
                status="POSTED",
                amount=amount,
                currency="INR",
                source_account=debit,
                destination_account=credit,
                actor=command.actor,
                related_transaction_id=command.related_transaction_id,
                correlation_id=(get_correlation_id() or new_uuid())[:36],
                note=(command.note or command.remark or None),
            )
        except IntegrityError as exc:
            last_exc = exc
            continue
    raise DomainError(ErrorCode.INTERNAL_ERROR, "Could not allocate transaction reference.") from last_exc


def _insert_detail(
    command: MoneyCommand, tx: Transaction, debit: Account, credit: Account
) -> None:
    if command.type == "DEPOSIT":
        Deposit.objects.create(
            transaction=tx,
            account=credit,
            funding_account=debit,
            initiated_by=command.actor,
            remark=command.remark,
        )
    elif command.type == "WITHDRAWAL":
        Withdrawal.objects.create(
            transaction=tx,
            account=debit,
            funding_account=credit,
        )
    elif command.type == "TRANSFER":
        Transfer.objects.create(
            transaction=tx,
            source_account=debit,
            destination_account=credit,
            beneficiary_id=command.beneficiary_id,
        )
    elif command.type == "REVERSAL":
        original_tx_id = command.original_transaction_id or command.related_transaction_id
        PaymentReversal.objects.create(
            transaction=tx,
            original_transaction_id=original_tx_id,
            original_payment_id=command.original_payment_id or command.payment_id,
            reason=(command.reversal_reason or command.note or "reversal")[:255],
            reversed_by=command.actor,
        )


def _insert_ledger(
    tx: Transaction, debit: Account, credit: Account, amount: Decimal
) -> None:
    LedgerEntry.objects.create(
        transaction=tx,
        account=debit,
        direction=DEBIT,
        amount=amount,
        currency="INR",
        balance_after=debit.balance,
    )
    LedgerEntry.objects.create(
        transaction=tx,
        account=credit,
        direction=CREDIT,
        amount=amount,
        currency="INR",
        balance_after=credit.balance,
    )


def _maybe_park_refund(command: MoneyCommand, debit: Account, amount) -> dict | None:
    """SUCCESS → REFUND_REQUESTED when the original payee no longer has the funds."""
    if command.type != "REFUND" or not command.refund_requested_if_insufficient:
        return None
    if not command.payment_id:
        return None
    if money(debit.balance) >= amount:
        return None
    payment = Payment.objects.select_for_update().get(pk=command.payment_id)
    if payment.status == "REFUND_REQUESTED":
        body = payment.public_dict()
        IdempotencyKey.objects.filter(
            actor=command.actor, idempotency_key=command.idempotency_key
        ).update(response_code=200, response_body=body)
        return {"status": 200, "body": body}
    if payment.status != "SUCCESS":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Payment cannot be refunded.")
    parked = cas_status(str(payment.id), "SUCCESS", "REFUND_REQUESTED")
    queue_event(
        "REFUND_REQUESTED",
        {"payment_id": str(parked.id), "amount": money_str(parked.amount)},
        aggregate_type="payment",
        aggregate_id=str(parked.id),
    )
    body = parked.public_dict()
    IdempotencyKey.objects.filter(
        actor=command.actor, idempotency_key=command.idempotency_key
    ).update(response_code=200, response_body=body)
    return {"status": 200, "body": body}


def _apply_payment(
    command: MoneyCommand, tx: Transaction, debit: Account, credit: Account
) -> Payment | None:
    if command.type == "UPI_PAY":
        return Payment.objects.create(
            kind=command.payment_kind or "SEND",
            channel=command.payment_channel or "VPA",
            status="SUCCESS",
            amount=tx.amount,
            currency="INR",
            payer_account=debit,
            payee_account=credit,
            payer_vpa_normalized=command.payer_vpa_normalized,
            payee_vpa_normalized=command.payee_vpa_normalized,
            transaction=tx,
            note=command.note,
            actor=command.actor,
            correlation_id=tx.correlation_id,
            simulation=True,
        )
    if command.type == "UPI_COLLECT_FULFILL":
        if not command.payment_id:
            raise DomainError(ErrorCode.INTERNAL_ERROR, "Collect fulfill requires a payment id.")
        payment = cas_status(
            command.payment_id,
            command.cas_from or "INITIATED",
            command.cas_to or "SUCCESS",
            transaction_id=str(tx.id),
            payer_account_id=str(debit.id),
            payer_vpa_normalized=command.payer_vpa_normalized,
        )
        PaymentRequest.objects.filter(pk=payment.id).update(
            accepted_at=timezone.now(),
            accepted_by_id=command.actor.id,
            payer_account_id=str(debit.id),
        )
        return payment
    if command.type == "REFUND":
        if not command.payment_id:
            return None
        return cas_status(
            command.payment_id,
            command.cas_from or "SUCCESS",
            command.cas_to or "REFUNDED",
        )
    if command.type == "REVERSAL":
        if not command.payment_id:
            return None
        return cas_status(
            command.payment_id,
            command.cas_from or "SUCCESS",
            command.cas_to or "REVERSED",
        )
    return None


def _notify_and_audit(
    command: MoneyCommand,
    tx: Transaction,
    debit: Account,
    credit: Account,
    payment: Payment | None = None,
) -> None:
    queue_event(
        f"TX_{command.type}",
        {
            "transaction_id": str(tx.id),
            "reference": tx.reference,
            "amount": money_str(tx.amount),
            "source_account_id": str(debit.id),
            "destination_account_id": str(credit.id),
            "actor_user_id": str(command.actor.id),
        },
        aggregate_type="transaction",
        aggregate_id=str(tx.id),
    )
    pay_id = str(payment.id) if payment is not None else None
    _inbox(
        debit,
        kind=command.type,
        title=f"{command.type} posted",
        body=f"{money_str(tx.amount)} INR {command.type} {tx.reference}",
        tx=tx,
        payment_id=pay_id,
    )
    if str(debit.id) != str(credit.id):
        _inbox(
            credit,
            kind=command.type,
            title=f"{command.type} posted",
            body=f"{money_str(tx.amount)} INR {command.type} {tx.reference}",
            tx=tx,
            payment_id=pay_id,
        )


def _inbox(
    account: Account,
    *,
    kind: str,
    title: str,
    body: str,
    tx: Transaction,
    payment_id: str | None = None,
) -> None:
    if account.is_system or not account.customer_id:
        return
    Notification.objects.create(
        user_id=account.customer.user_id,
        kind=kind,
        title=title[:120],
        body=body[:512],
        related_transaction=tx,
        related_payment_id=payment_id,
    )

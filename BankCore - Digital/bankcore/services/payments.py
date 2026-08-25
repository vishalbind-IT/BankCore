"""UPI-style payment orchestration. Money still moves only via TransactionEngine."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.banking.models import Account
from apps.common.fields import new_uuid
from apps.common.request_context import get_correlation_id
from apps.identity.constants import (
    PERM_PAYMENTS_COLLECT,
    PERM_PAYMENTS_REFUND,
    PERM_PAYMENTS_REVERSE,
    PERM_PAYMENTS_SEND,
)
from apps.identity.models import User
from apps.notifications.models import Notification
from apps.payments.models import Payment, PaymentRequest, cas_status
from domain.errors import DomainError, ErrorCode
from domain.money import ZERO, money, money_str
from services.customers import require_customer
from services.events import queue_event
from services.qr import verify_qr_payload
from services.rbac import has_permission
from services.transaction_engine import MoneyCommand, TransactionEngine, canonical_hash, reserve_idempotency
from services.upi import primary_vpa_for_account, resolve_active_vpa


def public_payment(row: Payment, *, reference: str | None = None) -> dict:
    return row.public_dict(reference=reference)


def send_payment(
    *,
    actor: User,
    amount,
    idempotency_key: str,
    request_path: str,
    payer_vpa: str | None = None,
    payer_account_id: str | None = None,
    payee_vpa: str | None = None,
    qr_payload=None,
    note: str | None = None,
) -> dict:
    if not has_permission(actor, PERM_PAYMENTS_SEND):
        raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
    amt = _amount(amount)
    note_s = _note(note)
    channel = "VPA"
    qr_amount = None
    if qr_payload is not None:
        verified = verify_qr_payload(qr_payload)
        payee_vpa = verified["vpa"]
        qr_amount = verified["amount"]
        channel = "QR"
        if qr_amount and money_str(amt) != qr_amount:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "Amount does not match the QR payload.",
                details={"qr_amount": qr_amount},
            )
    if not payee_vpa:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "payee_vpa or qr_payload is required.")
    payee = resolve_active_vpa(payee_vpa)
    payer_acc, payer_vpa_n = _resolve_payer(actor, payer_vpa, payer_account_id)
    _forbid_self(payer_acc, payee.account)
    payload = {
        "amount": money_str(amt),
        "payer_vpa": payer_vpa_n,
        "payer_account_id": str(payer_acc.id),
        "payee_vpa": payee.vpa_normalized,
        "channel": channel,
        "note": note_s,
    }
    command = MoneyCommand(
        type="UPI_PAY",
        amount=amt,
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=canonical_hash(payload),
        request_path=request_path,
        source_account_id=str(payer_acc.id),
        destination_account_id=str(payee.account_id),
        note=note_s,
        payment_kind="SEND",
        payment_channel=channel,
        payer_vpa_normalized=payer_vpa_n,
        payee_vpa_normalized=payee.vpa_normalized,
    )
    return TransactionEngine.execute(command)


def create_collect(
    *,
    actor: User,
    amount,
    idempotency_key: str,
    request_path: str,
    requester_vpa: str | None = None,
    requester_account_id: str | None = None,
    payer_vpa: str | None = None,
    payer_account_id: str | None = None,
    note: str | None = None,
    expires_in_seconds: int | None = None,
) -> dict:
    if not has_permission(actor, PERM_PAYMENTS_COLLECT):
        raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
    amt = _amount(amount)
    note_s = _note(note)
    requester_acc, requester_vpa_n = _resolve_payer(actor, requester_vpa, requester_account_id)
    channel = "VPA"
    payer_acc = None
    payer_vpa_n = None
    if payer_vpa:
        payer_row = resolve_active_vpa(payer_vpa)
        payer_acc = payer_row.account
        payer_vpa_n = payer_row.vpa_normalized
        channel = "VPA"
    elif payer_account_id:
        payer_acc = _active_customer_account(payer_account_id)
        payer_vpa_n = primary_vpa_for_account(str(payer_acc.id))
        channel = "ACCOUNT"
    else:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "payer_vpa or payer_account_id is required.")
    _forbid_self(requester_acc, payer_acc)
    ttl = int(expires_in_seconds or getattr(settings, "COLLECT_TTL_SECONDS", 15 * 60))
    if ttl < 30 or ttl > 24 * 3600:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Collect expiry must be between 30 seconds and 24 hours.")
    expires_at = timezone.now() + timedelta(seconds=ttl)
    payload = {
        "amount": money_str(amt),
        "requester_account_id": str(requester_acc.id),
        "payer_account_id": str(payer_acc.id) if payer_acc else None,
        "payer_vpa": payer_vpa_n,
        "note": note_s,
        "expires_in_seconds": ttl,
    }
    with transaction.atomic():
        replay = reserve_idempotency(
            actor=actor,
            idempotency_key=idempotency_key,
            request_hash=canonical_hash(payload),
            request_path=request_path,
        )
        if replay is not None:
            return replay
        cid = (get_correlation_id() or new_uuid())[:36]
        payment = Payment.objects.create(
            kind="COLLECT",
            channel=channel,
            status="INITIATED",
            amount=amt,
            currency="INR",
            payer_account=payer_acc,
            payee_account=requester_acc,
            payer_vpa_normalized=payer_vpa_n,
            payee_vpa_normalized=requester_vpa_n,
            expires_at=expires_at,
            note=note_s,
            actor=actor,
            correlation_id=cid,
            simulation=True,
        )
        PaymentRequest.objects.create(
            payment=payment,
            requester_account=requester_acc,
            payer_account=payer_acc,
            expires_at=expires_at,
        )
        queue_event(
            "COLLECT_INITIATED",
            {
                "payment_id": str(payment.id),
                "amount": money_str(amt),
                "payer_vpa": payer_vpa_n,
            },
            aggregate_type="payment",
            aggregate_id=str(payment.id),
        )
        _notify_user(
            payer_acc.customer.user_id if payer_acc and payer_acc.customer_id else None,
            kind="COLLECT",
            title="Payment request received",
            body=f"{money_str(amt)} INR requested by {requester_vpa_n or 'a payee'}",
            payment_id=str(payment.id),
        )
        body = public_payment(payment)
        from apps.transactions.models import IdempotencyKey

        IdempotencyKey.objects.filter(actor=actor, idempotency_key=idempotency_key).update(
            response_code=201, response_body=body
        )
        return {"status": 201, "body": body}


def accept_collect(
    *,
    actor: User,
    payment_id: str,
    idempotency_key: str,
    request_path: str,
    payer_account_id: str | None = None,
    payer_vpa: str | None = None,
) -> dict:
    if not has_permission(actor, PERM_PAYMENTS_COLLECT):
        raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
    payment = _get_payment(payment_id)
    if payment.kind != "COLLECT":
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Not a collect request.")
    _expire_if_due(payment)
    payment.refresh_from_db()
    if payment.status != "INITIATED":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Collect is not open.")
    payer_acc, payer_vpa_n = _resolve_collect_payer(actor, payment, payer_account_id, payer_vpa)
    payee_acc = payment.payee_account
    if payee_acc is None:
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Collect payee account is missing.")
    _forbid_self(payer_acc, payee_acc)
    payload = {
        "payment_id": str(payment.id),
        "payer_account_id": str(payer_acc.id),
        "action": "accept",
    }
    command = MoneyCommand(
        type="UPI_COLLECT_FULFILL",
        amount=money(payment.amount),
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=canonical_hash(payload),
        request_path=request_path,
        source_account_id=str(payer_acc.id),
        destination_account_id=str(payee_acc.id),
        note=payment.note,
        payment_id=str(payment.id),
        payment_kind="COLLECT",
        payment_channel=payment.channel,
        payer_vpa_normalized=payer_vpa_n or payment.payer_vpa_normalized,
        payee_vpa_normalized=payment.payee_vpa_normalized,
        cas_from="INITIATED",
        cas_to="SUCCESS",
    )
    return TransactionEngine.execute(command)


def reject_collect(*, actor: User, payment_id: str) -> dict:
    if not has_permission(actor, PERM_PAYMENTS_COLLECT):
        raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
    with transaction.atomic():
        payment = _lock_payment(payment_id)
        _assert_collect_payer(actor, payment)
        _expire_if_due(payment)
        payment.refresh_from_db()
        if payment.status != "INITIATED":
            raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Collect is not open.")
        payment = cas_status(str(payment.id), "INITIATED", "FAILED")
        PaymentRequest.objects.filter(pk=payment.id).update(rejected_at=timezone.now())
        queue_event(
            "COLLECT_REJECTED",
            {"payment_id": str(payment.id)},
            aggregate_type="payment",
            aggregate_id=str(payment.id),
        )
        if payment.payee_account_id and payment.payee_account.customer_id:
            _notify_user(
                payment.payee_account.customer.user_id,
                kind="COLLECT_REJECTED",
                title="Payment request rejected",
                body=f"Collect {money_str(payment.amount)} INR was rejected.",
                payment_id=str(payment.id),
            )
        body = public_payment(payment)
    try:
        from services.risk import evaluate_payment_failure

        evaluate_payment_failure(payment)
    except Exception:
        pass
    return body


def refund_payment(
    *,
    actor: User,
    payment_id: str,
    idempotency_key: str,
    request_path: str,
    note: str | None = None,
) -> dict:
    if not has_permission(actor, PERM_PAYMENTS_REFUND):
        raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
    payment = _get_payment(payment_id)
    _assert_can_refund(actor, payment)
    if payment.status not in {"SUCCESS", "REFUND_REQUESTED"}:
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Payment cannot be refunded.")
    if not payment.transaction_id or not payment.payer_account_id or not payment.payee_account_id:
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Payment has no posted legs to reverse.")
    payload = {"payment_id": str(payment.id), "action": "refund"}
    command = MoneyCommand(
        type="REFUND",
        amount=money(payment.amount),
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=canonical_hash(payload),
        request_path=request_path,
        # wallet: debit original payee, credit original payer
        source_account_id=str(payment.payee_account_id),
        destination_account_id=str(payment.payer_account_id),
        note=_note(note) or payment.note,
        related_transaction_id=str(payment.transaction_id),
        payment_id=str(payment.id),
        original_payment_id=str(payment.id),
        original_transaction_id=str(payment.transaction_id),
        cas_from=payment.status,
        cas_to="REFUNDED",
        refund_requested_if_insufficient=(payment.status == "SUCCESS"),
    )
    return TransactionEngine.execute(command)


def reverse_payment(
    *,
    actor: User,
    payment_id: str,
    idempotency_key: str,
    request_path: str,
    reason: str,
) -> dict:
    if not has_permission(actor, PERM_PAYMENTS_REVERSE):
        raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
    reason_s = (reason or "").strip()
    if not reason_s:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Reversal reason is required.")
    payment = _get_payment(payment_id)
    if payment.status != "SUCCESS":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Only a SUCCESS payment can be reversed.")
    if not payment.transaction_id or not payment.payer_account_id or not payment.payee_account_id:
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Payment has no posted legs to reverse.")
    payload = {"payment_id": str(payment.id), "action": "reverse", "reason": reason_s[:255]}
    command = MoneyCommand(
        type="REVERSAL",
        amount=money(payment.amount),
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=canonical_hash(payload),
        request_path=request_path,
        source_account_id=str(payment.payee_account_id),
        destination_account_id=str(payment.payer_account_id),
        note=reason_s[:140],
        related_transaction_id=str(payment.transaction_id),
        payment_id=str(payment.id),
        original_payment_id=str(payment.id),
        original_transaction_id=str(payment.transaction_id),
        reversal_reason=reason_s[:255],
        cas_from="SUCCESS",
        cas_to="REVERSED",
    )
    return TransactionEngine.execute(command)


def get_visible_payment(user: User, payment_id: str) -> Payment:
    payment = _get_payment(payment_id)
    if not _is_visible(user, payment):
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
    return payment


def list_visible_payments(user: User, *, status: str | None = None, kind: str | None = None, limit: int = 20, offset: int = 0):
    qs = Payment.objects.select_related("transaction").filter(_visibility_q(user)).order_by("-created_at")
    if status:
        qs = qs.filter(status=status)
    if kind:
        qs = qs.filter(kind=kind)
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    rows = list(qs[offset : offset + limit])
    return [public_payment(p) for p in rows]


def expire_initiated_payments(limit: int = 100) -> int:
    now = timezone.now()
    qs = (
        Payment.objects.select_related("payee_account__customer")
        .filter(status="INITIATED", expires_at__lte=now)
        .order_by("id")
    )
    lock_kw: dict = {}
    if getattr(connection.features, "has_select_for_update_skip_locked", False):
        lock_kw["skip_locked"] = True
    count = 0
    with transaction.atomic():
        rows = list(qs.select_for_update(**lock_kw)[:limit])
        for row in rows:
            try:
                cas_status(str(row.id), "INITIATED", "EXPIRED")
            except DomainError:
                continue
            count += 1
            queue_event(
                "COLLECT_EXPIRED",
                {"payment_id": str(row.id)},
                aggregate_type="payment",
                aggregate_id=str(row.id),
            )
            if row.payee_account_id and row.payee_account and row.payee_account.customer_id:
                _notify_user(
                    row.payee_account.customer.user_id,
                    kind="COLLECT_EXPIRED",
                    title="Payment request expired",
                    body=f"Collect {money_str(row.amount)} INR expired.",
                    payment_id=str(row.id),
                )
    return count


def _amount(value):
    amt = money(value)
    if amt <= ZERO:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Amount must be greater than zero.")
    return amt


def _note(note: str | None) -> str | None:
    if note is None:
        return None
    s = str(note).strip()
    return s[:140] if s else None


def _active_customer_account(account_id: str) -> Account:
    try:
        account = Account.objects.select_related("customer").get(pk=account_id)
    except Account.DoesNotExist as exc:
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Account not found.") from exc
    if account.is_system or account.status == "CLOSED":
        raise DomainError(ErrorCode.ACCOUNT_INVALID, "Account is not payable.")
    return account


def _resolve_payer(actor: User, payer_vpa: str | None, payer_account_id: str | None) -> tuple[Account, str | None]:
    customer = require_customer(actor)
    if payer_vpa:
        row = resolve_active_vpa(payer_vpa)
        if row.customer_id != customer.id:
            raise DomainError(ErrorCode.FORBIDDEN, "Not the VPA owner.")
        return row.account, row.vpa_normalized
    if payer_account_id:
        account = _active_customer_account(payer_account_id)
        if account.customer_id != customer.id:
            raise DomainError(ErrorCode.FORBIDDEN, "Not the account owner.")
        return account, primary_vpa_for_account(str(account.id))
    raise DomainError(ErrorCode.VALIDATION_ERROR, "payer_vpa or payer_account_id is required.")


def _resolve_collect_payer(
    actor: User, payment: Payment, payer_account_id: str | None, payer_vpa: str | None
) -> tuple[Account, str | None]:
    customer = require_customer(actor)
    if payer_vpa:
        row = resolve_active_vpa(payer_vpa)
        if row.customer_id != customer.id:
            raise DomainError(ErrorCode.FORBIDDEN, "Not the VPA owner.")
        return row.account, row.vpa_normalized
    if payer_account_id:
        account = _active_customer_account(payer_account_id)
        if account.customer_id != customer.id:
            raise DomainError(ErrorCode.FORBIDDEN, "Not the account owner.")
        return account, primary_vpa_for_account(str(account.id))
    if payment.payer_account_id:
        account = _active_customer_account(str(payment.payer_account_id))
        if account.customer_id != customer.id:
            raise DomainError(ErrorCode.FORBIDDEN, "Not the collect payer.")
        return account, payment.payer_vpa_normalized
    if payment.payer_vpa_normalized:
        row = resolve_active_vpa(payment.payer_vpa_normalized)
        if row.customer_id != customer.id:
            raise DomainError(ErrorCode.FORBIDDEN, "Not the collect payer.")
        return row.account, row.vpa_normalized
    raise DomainError(ErrorCode.VALIDATION_ERROR, "Payer account is required to accept.")


def _assert_collect_payer(actor: User, payment: Payment) -> None:
    customer = require_customer(actor)
    if payment.payer_account_id:
        acc = payment.payer_account
        if acc and acc.customer_id == customer.id:
            return
    if payment.payer_vpa_normalized:
        from apps.payments.models import UpiId

        if UpiId.objects.filter(
            customer=customer, vpa_normalized=payment.payer_vpa_normalized, status="ACTIVE"
        ).exists():
            return
    raise DomainError(ErrorCode.FORBIDDEN, "Not the collect payer.")


def _assert_can_refund(actor: User, payment: Payment) -> None:
    if has_permission(actor, PERM_PAYMENTS_REVERSE):
        return
    if payment.payer_account_id:
        acc = payment.payer_account
        if acc and acc.customer and acc.customer.user_id == actor.id:
            return
    raise DomainError(ErrorCode.FORBIDDEN, "Only the original payer (or staff) can refund.")


def _forbid_self(a: Account, b: Account) -> None:
    if str(a.id) == str(b.id):
        raise DomainError(ErrorCode.SELF_PAYMENT_FORBIDDEN, "Cannot pay the same account.")
    if a.customer_id and b.customer_id and a.customer_id == b.customer_id:
        raise DomainError(ErrorCode.SELF_PAYMENT_FORBIDDEN, "Self-payment is forbidden for UPI-style transfers.")


def _get_payment(payment_id: str) -> Payment:
    try:
        return Payment.objects.select_related(
            "transaction",
            "payer_account",
            "payer_account__customer",
            "payee_account",
            "payee_account__customer",
        ).get(pk=payment_id)
    except Payment.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc


def _lock_payment(payment_id: str) -> Payment:
    try:
        return (
            Payment.objects.select_for_update()
            .select_related("payer_account__customer", "payee_account__customer")
            .get(pk=payment_id)
        )
    except Payment.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc


def _expire_if_due(payment: Payment) -> None:
    if payment.status == "INITIATED" and payment.expires_at and payment.expires_at <= timezone.now():
        try:
            cas_status(str(payment.id), "INITIATED", "EXPIRED")
        except DomainError:
            return


def _visibility_q(user: User) -> Q:
    account_ids = Account.objects.filter(customer__user=user, is_system=False).values_list("id", flat=True)
    from apps.payments.models import UpiId

    vpas = UpiId.objects.filter(customer__user=user).values_list("vpa_normalized", flat=True)
    return (
        Q(payer_account_id__in=account_ids)
        | Q(payee_account_id__in=account_ids)
        | Q(payer_vpa_normalized__in=vpas)
        | Q(payee_vpa_normalized__in=vpas)
        | Q(actor=user)
    )


def _is_visible(user: User, payment: Payment) -> bool:
    return Payment.objects.filter(pk=payment.id).filter(_visibility_q(user)).exists()


def _notify_user(user_id, *, kind: str, title: str, body: str, payment_id: str) -> None:
    if not user_id:
        return
    Notification.objects.create(
        user_id=user_id,
        kind=kind[:32],
        title=title[:120],
        body=body[:512],
        related_payment_id=payment_id,
    )

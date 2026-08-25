"""Educational rule engine. Opens staff reviews. Never freezes, reverses, or rejects money."""
from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from apps.banking.models import Beneficiary
from apps.customers.models import Customer
from apps.identity.models import LoginAttempt, User
from apps.payments.models import Payment
from apps.risk.models import RiskReview
from apps.transactions.models import Transaction
from domain.money import money
from domain.risk import (
    Finding,
    auth_failures,
    beneficiary_churn,
    failed_payments,
    frequent_transfers,
    large_amount,
    velocity,
)
from services.events import queue_fraud_event

logger = logging.getLogger("bankcore.risk")

DEBIT_TYPES = frozenset(
    {"WITHDRAWAL", "TRANSFER", "UPI_PAY", "UPI_COLLECT_FULFILL", "REFUND", "REVERSAL"}
)
TRANSFERISH = frozenset({"TRANSFER", "UPI_PAY", "UPI_COLLECT_FULFILL"})


def _cfg_money(name: str, default: str) -> Decimal:
    return money(getattr(settings, name, default))


def _cfg_int(name: str, default: int) -> int:
    return int(getattr(settings, name, default))


def public_review(row: RiskReview) -> dict:
    return {
        "id": str(row.id),
        "rule_id": row.rule_id,
        "score": row.score,
        "severity": row.severity,
        "reason": row.reason,
        "status": row.status,
        "transaction_id": str(row.transaction_id) if row.transaction_id else None,
        "payment_id": str(row.payment_id) if row.payment_id else None,
        "customer_id": str(row.customer_id) if row.customer_id else None,
        "resolved_by_id": str(row.resolved_by_id) if row.resolved_by_id else None,
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "auto_blocked": False,
        "simulation": True,
    }


def evaluate_transaction(tx: Transaction | str, payment_id: str | None = None) -> list[RiskReview]:
    if isinstance(tx, str):
        tx = Transaction.objects.select_related(
            "source_account__customer", "destination_account__customer"
        ).get(pk=tx)
    findings: list[Finding] = []
    amt = money(tx.amount)
    large = large_amount(
        amt,
        medium=_cfg_money("RISK_LARGE_MEDIUM", "10000.00"),
        high=_cfg_money("RISK_LARGE_HIGH", "25000.00"),
    )
    if large:
        findings.append(large)

    minutes = _cfg_int("RISK_VELOCITY_MINUTES", 10)
    since = timezone.now() - timedelta(minutes=minutes)
    vel_count = Transaction.objects.filter(
        source_account_id=tx.source_account_id,
        type__in=DEBIT_TYPES,
        posted_at__gte=since,
    ).count()
    vel = velocity(vel_count, limit=_cfg_int("RISK_VELOCITY_COUNT", 5), minutes=minutes)
    if vel:
        findings.append(vel)

    hours = _cfg_int("RISK_TRANSFER_HOURS", 24)
    since_h = timezone.now() - timedelta(hours=hours)
    customer = None
    if tx.source_account and not tx.source_account.is_system:
        customer = tx.source_account.customer
    if customer:
        freq_count = Transaction.objects.filter(
            source_account__customer=customer,
            type__in=TRANSFERISH,
            posted_at__gte=since_h,
        ).count()
        freq = frequent_transfers(
            freq_count, limit=_cfg_int("RISK_TRANSFER_COUNT", 8), hours=hours
        )
        if freq:
            findings.append(freq)

    created: list[RiskReview] = []
    for finding in findings:
        row = _open_review(
            finding,
            transaction_id=str(tx.id),
            payment_id=payment_id,
            customer_id=str(customer.id) if customer else None,
        )
        if row:
            created.append(row)
    return created


def evaluate_payment_failure(payment: Payment) -> list[RiskReview]:
    minutes = _cfg_int("RISK_FAILED_PAY_MINUTES", 60)
    since = timezone.now() - timedelta(minutes=minutes)
    customer_id = None
    if payment.actor_id:
        cust = Customer.objects.filter(user_id=payment.actor_id).first()
        customer_id = str(cust.id) if cust else None
    count = Payment.objects.filter(status="FAILED", created_at__gte=since)
    if customer_id:
        count = count.filter(actor_id=payment.actor_id)
    n = count.count()
    finding = failed_payments(n, limit=_cfg_int("RISK_FAILED_PAY_COUNT", 3), minutes=minutes)
    if not finding:
        return []
    row = _open_review(
        finding,
        payment_id=str(payment.id),
        customer_id=customer_id,
    )
    return [row] if row else []


def evaluate_auth(user: User | None) -> list[RiskReview]:
    if user is None:
        return []
    minutes = _cfg_int("RISK_AUTH_FAIL_MINUTES", 15)
    since = timezone.now() - timedelta(minutes=minutes)
    n = LoginAttempt.objects.filter(user=user, success=False, created_at__gte=since).count()
    finding = auth_failures(
        n,
        limit=_cfg_int("RISK_AUTH_FAIL_COUNT", 4),
        minutes=minutes,
        locked=user.is_locked(),
    )
    if not finding:
        return []
    customer = Customer.objects.filter(user=user).first()
    row = _open_review(
        finding,
        customer_id=str(customer.id) if customer else None,
    )
    return [row] if row else []


def evaluate_beneficiary(customer: Customer) -> list[RiskReview]:
    minutes = _cfg_int("RISK_BENEFICIARY_MINUTES", 60)
    since = timezone.now() - timedelta(minutes=minutes)
    n = Beneficiary.objects.filter(customer=customer, created_at__gte=since).count()
    finding = beneficiary_churn(n, limit=_cfg_int("RISK_BENEFICIARY_COUNT", 3), minutes=minutes)
    if not finding:
        return []
    row = _open_review(finding, customer_id=str(customer.id))
    return [row] if row else []


def safe_evaluate_posted(tx_id: str | None, payment_id: str | None = None) -> None:
    """After money COMMIT. Failures are logged; they must not raise to HTTP."""
    if not tx_id:
        return
    try:
        evaluate_transaction(tx_id, payment_id=payment_id)
    except Exception:
        logger.exception("risk evaluate_transaction failed tx=%s", tx_id)


def _open_review(
    finding: Finding,
    *,
    transaction_id: str | None = None,
    payment_id: str | None = None,
    customer_id: str | None = None,
) -> RiskReview | None:
    qs = RiskReview.objects.filter(rule_id=finding.rule_id, status="OPEN")
    if transaction_id:
        qs = qs.filter(transaction_id=transaction_id)
    elif payment_id:
        qs = qs.filter(payment_id=payment_id)
    elif customer_id:
        window = timezone.now() - timedelta(minutes=30)
        qs = qs.filter(customer_id=customer_id, created_at__gte=window)
    else:
        return None
    if qs.exists():
        return None
    row = RiskReview.objects.create(
        rule_id=finding.rule_id,
        score=finding.score,
        severity=finding.severity,
        reason=finding.reason[:512],
        status="OPEN",
        transaction_id=transaction_id,
        payment_id=payment_id,
        customer_id=customer_id,
    )
    queue_fraud_event(
        rule_id=finding.rule_id,
        reason=finding.reason,
        score=finding.score,
        transaction_id=transaction_id,
        payment_id=payment_id,
        review_id=str(row.id),
    )
    return row


def list_reviews(*, status: str | None = None, limit: int = 50, offset: int = 0) -> list[RiskReview]:
    qs = RiskReview.objects.order_by("-created_at")
    if status:
        qs = qs.filter(status=status)
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    return list(qs[offset : offset + limit])


def get_review(review_id: str) -> RiskReview:
    from domain.errors import DomainError, ErrorCode

    try:
        return RiskReview.objects.get(pk=review_id)
    except RiskReview.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc


def resolve_review(review: RiskReview, *, actor: User, status: str) -> RiskReview:
    from domain.errors import DomainError, ErrorCode

    allowed = {"ACKNOWLEDGED", "DISMISSED", "ESCALATED"}
    if status not in allowed:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Status must be ACKNOWLEDGED, DISMISSED, or ESCALATED.")
    if review.status != "OPEN":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Only OPEN reviews can be resolved.")
    review.status = status
    review.resolved_by = actor
    review.resolved_at = timezone.now()
    review.save(update_fields=["status", "resolved_by", "resolved_at", "updated_at"])
    return review


def scan_recent() -> int:
    """Worker backup: auth lockouts and recent txs. Never touches balances."""
    created = 0
    since = timezone.now() - timedelta(minutes=15)
    for tx in Transaction.objects.filter(posted_at__gte=since).iterator():
        created += len(evaluate_transaction(tx))
    locked = User.objects.filter(locked_until__gt=timezone.now())
    for user in locked.iterator():
        created += len(evaluate_auth(user))
    return created

from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.fields import UUID36Field, new_uuid
from domain.money import money_str

PAYMENT_KINDS = ("SEND", "COLLECT")
PAYMENT_CHANNELS = ("VPA", "QR", "ACCOUNT")
PAYMENT_STATUSES = (
    "INITIATED",
    "SUCCESS",
    "FAILED",
    "EXPIRED",
    "REFUND_REQUESTED",
    "REFUNDED",
    "REVERSED",
)
UPI_STATUSES = ("ACTIVE", "INACTIVE")

# Contract §6.5 — PROCESSING is never a stored state.
ALLOWED_TRANSITIONS = frozenset(
    {
        ("INITIATED", "SUCCESS"),
        ("INITIATED", "FAILED"),
        ("INITIATED", "EXPIRED"),
        ("SUCCESS", "REFUNDED"),
        ("SUCCESS", "REFUND_REQUESTED"),
        ("SUCCESS", "REVERSED"),
        ("REFUND_REQUESTED", "REFUNDED"),
        ("REFUND_REQUESTED", "SUCCESS"),
    }
)


def cas_status(payment_id: str, expected: str, new: str, **updates) -> "Payment":
    from domain.errors import DomainError, ErrorCode

    if new == "PROCESSING" or expected == "PROCESSING":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "PROCESSING is not persisted in v1.")
    if (expected, new) not in ALLOWED_TRANSITIONS:
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Illegal payment status transition.")
    n = Payment.objects.filter(pk=payment_id, status=expected).update(status=new, **updates)
    if n != 1:
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Payment is not in the expected state.")
    return Payment.objects.select_related("transaction").get(pk=payment_id)


class UpiId(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.RESTRICT,
        related_name="upi_ids",
        db_column="customer_id",
    )
    account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="upi_ids",
        db_column="account_id",
    )
    vpa = models.CharField(max_length=265)
    vpa_normalized = models.CharField(max_length=265, unique=True)
    is_primary = models.BooleanField(default=False)
    status = models.CharField(max_length=16, default="ACTIVE")
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "upi_ids"
        indexes = [
            models.Index(fields=["account"], name="idx_upi_account"),
            models.Index(fields=["customer", "deactivated_at"], name="idx_upi_customer"),
        ]
        constraints = [
            models.CheckConstraint(
                check=models.Q(status__in=UPI_STATUSES), name="chk_upi_status"
            ),
        ]


class Payment(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    kind = models.CharField(max_length=16)
    channel = models.CharField(max_length=16)
    status = models.CharField(max_length=24)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    payer_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="payments_as_payer",
        db_column="payer_account_id",
    )
    payee_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="payments_as_payee",
        db_column="payee_account_id",
    )
    payer_vpa_normalized = models.CharField(max_length=265, null=True, blank=True)
    payee_vpa_normalized = models.CharField(max_length=265, null=True, blank=True)
    transaction = models.OneToOneField(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="payment",
        db_column="transaction_id",
    )
    related_payment = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="followups",
        db_column="related_payment_id",
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=140, null=True, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="payments_initiated",
        db_column="actor_user_id",
    )
    correlation_id = models.CharField(max_length=36)
    simulation = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payments"
        indexes = [
            models.Index(fields=["status", "expires_at"], name="idx_payments_status_exp"),
            models.Index(fields=["payer_account", "created_at"], name="idx_payments_payer"),
            models.Index(fields=["payee_account", "created_at"], name="idx_payments_payee"),
            models.Index(fields=["actor", "created_at"], name="idx_payments_actor"),
        ]
        constraints = [
            models.CheckConstraint(check=models.Q(kind__in=PAYMENT_KINDS), name="chk_pay_kind"),
            models.CheckConstraint(
                check=models.Q(channel__in=PAYMENT_CHANNELS), name="chk_pay_channel"
            ),
            models.CheckConstraint(
                check=models.Q(status__in=PAYMENT_STATUSES), name="chk_pay_status"
            ),
            models.CheckConstraint(check=models.Q(amount__gt=0), name="chk_pay_amount"),
            models.CheckConstraint(check=models.Q(currency="INR"), name="chk_pay_currency"),
            models.CheckConstraint(check=models.Q(simulation=True), name="chk_pay_simulation"),
        ]

    def public_dict(self, *, reference: str | None = None) -> dict:
        if reference is None and self.transaction_id:
            reference = getattr(self.transaction, "reference", None)
        return {
            "id": str(self.id),
            "kind": self.kind,
            "channel": self.channel,
            "status": self.status,
            "amount": money_str(self.amount),
            "currency": self.currency,
            "payer_account_id": str(self.payer_account_id) if self.payer_account_id else None,
            "payee_account_id": str(self.payee_account_id) if self.payee_account_id else None,
            "payer_vpa": self.payer_vpa_normalized,
            "payee_vpa": self.payee_vpa_normalized,
            "transaction_id": str(self.transaction_id) if self.transaction_id else None,
            "reference": reference,
            "related_payment_id": str(self.related_payment_id) if self.related_payment_id else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "note": self.note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "simulation": True,
        }


class PaymentRequest(models.Model):
    payment = models.OneToOneField(
        Payment,
        on_delete=models.RESTRICT,
        primary_key=True,
        related_name="request",
        db_column="payment_id",
    )
    requester_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="collect_requests",
        db_column="requester_account_id",
    )
    payer_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="collect_as_payer",
        db_column="payer_account_id",
    )
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="collects_accepted",
        db_column="accepted_by_user_id",
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_requests"


class PaymentReversal(models.Model):
    transaction = models.OneToOneField(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        primary_key=True,
        related_name="reversal_detail",
        db_column="transaction_id",
    )
    original_transaction = models.ForeignKey(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        related_name="reversals",
        db_column="original_transaction_id",
    )
    original_payment = models.ForeignKey(
        Payment,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="reversals",
        db_column="original_payment_id",
    )
    reason = models.CharField(max_length=255)
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="payment_reversals",
        db_column="reversed_by_user_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_reversals"

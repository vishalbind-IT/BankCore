from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.fields import UUID36Field, new_uuid

TX_TYPES = (
    "DEPOSIT",
    "WITHDRAWAL",
    "TRANSFER",
    "UPI_PAY",
    "UPI_COLLECT_FULFILL",
    "REFUND",
    "REVERSAL",
)


class Transaction(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    reference = models.CharField(max_length=32, unique=True)
    type = models.CharField(max_length=32)
    status = models.CharField(max_length=16, default="POSTED")
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    source_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="debits",
        db_column="source_account_id",
    )
    destination_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="credits",
        db_column="destination_account_id",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="posted_transactions",
        db_column="actor_user_id",
    )
    related_transaction = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="followups",
        db_column="related_transaction_id",
    )
    correlation_id = models.CharField(max_length=36, db_index=True)
    note = models.CharField(max_length=140, null=True, blank=True)
    posted_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "transactions"
        indexes = [
            models.Index(fields=["source_account", "posted_at"], name="idx_tx_source_posted"),
            models.Index(fields=["destination_account", "posted_at"], name="idx_tx_dest_posted"),
            models.Index(fields=["actor", "posted_at"], name="idx_tx_actor_posted"),
            models.Index(fields=["type", "posted_at"], name="idx_tx_type_posted"),
        ]
        constraints = [
            models.CheckConstraint(check=models.Q(status="POSTED"), name="chk_tx_status"),
            models.CheckConstraint(check=models.Q(amount__gt=0), name="chk_tx_amount"),
            models.CheckConstraint(check=models.Q(currency="INR"), name="chk_tx_currency"),
            models.CheckConstraint(check=models.Q(type__in=TX_TYPES), name="chk_tx_type"),
        ]


class Deposit(models.Model):
    transaction = models.OneToOneField(
        Transaction, on_delete=models.RESTRICT, primary_key=True, db_column="transaction_id"
    )
    account = models.ForeignKey(
        "banking.Account", on_delete=models.RESTRICT, related_name="deposit_details", db_column="account_id"
    )
    funding_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="deposit_funding_details",
        db_column="funding_account_id",
    )
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="deposits_initiated",
        db_column="initiated_by_user_id",
    )
    remark = models.CharField(max_length=140, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "deposits"


class Withdrawal(models.Model):
    transaction = models.OneToOneField(
        Transaction, on_delete=models.RESTRICT, primary_key=True, db_column="transaction_id"
    )
    account = models.ForeignKey(
        "banking.Account", on_delete=models.RESTRICT, related_name="withdrawal_details", db_column="account_id"
    )
    funding_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="withdrawal_funding_details",
        db_column="funding_account_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "withdrawals"


class Transfer(models.Model):
    transaction = models.OneToOneField(
        Transaction, on_delete=models.RESTRICT, primary_key=True, db_column="transaction_id"
    )
    source_account = models.ForeignKey(
        "banking.Account", on_delete=models.RESTRICT, related_name="transfer_sources", db_column="source_account_id"
    )
    destination_account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="transfer_destinations",
        db_column="destination_account_id",
    )
    beneficiary = models.ForeignKey(
        "banking.Beneficiary",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="transfers",
        db_column="beneficiary_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "transfers"


class IdempotencyKey(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="idempotency_keys",
        db_column="actor_user_id",
    )
    idempotency_key = models.CharField(max_length=255)
    request_hash = models.CharField(max_length=64)
    request_method = models.CharField(max_length=8)
    request_path = models.CharField(max_length=255)
    response_code = models.SmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "idempotency_keys"
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="uq_idem_actor_key"
            )
        ]

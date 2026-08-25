from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models

from apps.common.fields import UUID36Field, new_uuid
from domain.money import ZERO, money_str

ACCOUNT_STATUS = ("ACTIVE", "FROZEN", "CLOSED")


class AccountType(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64)
    min_balance = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    daily_debit_limit = models.DecimalField(max_digits=15, decimal_places=2)
    max_txn_amount = models.DecimalField(max_digits=15, decimal_places=2)
    customer_openable = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "account_types"

    def __str__(self) -> str:
        return self.code


class Account(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="accounts",
        db_column="customer_id",
    )
    account_type = models.ForeignKey(
        AccountType, on_delete=models.RESTRICT, related_name="accounts", db_column="account_type_id"
    )
    account_number = models.CharField(max_length=12, unique=True)
    is_system = models.BooleanField(default=False)
    status = models.CharField(max_length=16, default="ACTIVE")
    balance = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    currency = models.CharField(max_length=3, default="INR")
    opened_at = models.DateTimeField(auto_now_add=True)
    frozen_at = models.DateTimeField(null=True, blank=True)
    frozen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="frozen_accounts",
        db_column="frozen_by_id",
    )
    freeze_reason = models.CharField(max_length=255, null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="closed_accounts",
        db_column="closed_by_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accounts"
        indexes = [
            models.Index(fields=["customer", "status"], name="idx_accounts_customer_status"),
        ]
        constraints = [
            models.CheckConstraint(
                check=models.Q(status__in=ACCOUNT_STATUS), name="chk_accounts_status"
            ),
            models.CheckConstraint(check=models.Q(currency="INR"), name="chk_accounts_currency"),
            models.CheckConstraint(
                check=(
                    models.Q(is_system=True, customer_id__isnull=True)
                    | models.Q(is_system=False, customer_id__isnull=False)
                ),
                name="chk_accounts_system_owner",
            ),
            models.CheckConstraint(
                check=~(models.Q(is_system=False) & models.Q(balance__lt=0)),
                name="chk_accounts_customer_balance",
            ),
        ]

    def available_balance(self) -> Decimal:
        if self.status == "FROZEN":
            return ZERO
        if self.customer_id and getattr(self.customer, "status", "ACTIVE") != "ACTIVE":
            return ZERO
        return self.balance

    def public_money(self) -> dict:
        return {
            "balance": money_str(self.balance),
            "available_balance": money_str(self.available_balance()),
            "currency": self.currency,
        }


class Beneficiary(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.RESTRICT,
        related_name="beneficiaries",
        db_column="customer_id",
    )
    nickname = models.CharField(max_length=64)
    account_number = models.CharField(max_length=12, null=True, blank=True)
    vpa = models.CharField(max_length=265, null=True, blank=True)
    payee_account = models.ForeignKey(
        Account,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="incoming_beneficiaries",
        db_column="payee_account_id",
    )
    status = models.CharField(max_length=16, default="ACTIVE")
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "beneficiaries"


class TransactionLimit(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    account = models.OneToOneField(
        Account, on_delete=models.RESTRICT, related_name="limit_override", db_column="account_id"
    )
    daily_debit_limit = models.DecimalField(max_digits=15, decimal_places=2)
    max_txn_amount = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "transaction_limits"

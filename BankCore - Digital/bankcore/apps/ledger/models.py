from __future__ import annotations

from django.db import models

from apps.common.fields import UUID36Field, new_uuid

LEDGER_DIRECTIONS = ("DEBIT", "CREDIT")
RECON_STATUSES = ("RUNNING", "CLEAN", "MISMATCH", "ERROR")
RECON_KINDS = (
    "MISSING_LEDGER",
    "UNPAIRED",
    "AMOUNT",
    "BALANCE_DRIFT",
    "DUPLICATE",
)

_IMMUTABLE = "Ledger entries are insert-only."
_NO_DELETE = "Ledger entries cannot be deleted."


class LedgerQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError(_IMMUTABLE)

    def delete(self):
        raise ValueError(_NO_DELETE)

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError(_IMMUTABLE)


class LedgerEntry(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    transaction = models.ForeignKey(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        related_name="ledger_entries",
        db_column="transaction_id",
    )
    account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        related_name="ledger_entries",
        db_column="account_id",
    )
    direction = models.CharField(max_length=8)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    balance_after = models.DecimalField(max_digits=15, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = LedgerQuerySet.as_manager()

    class Meta:
        db_table = "ledger_entries"
        indexes = [
            models.Index(fields=["account", "created_at"], name="idx_ledger_account_created"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "direction"], name="uq_ledger_tx_direction"
            ),
            models.UniqueConstraint(
                fields=["transaction", "account"], name="uq_ledger_tx_account"
            ),
            models.CheckConstraint(
                check=models.Q(direction__in=LEDGER_DIRECTIONS), name="chk_ledger_direction"
            ),
            models.CheckConstraint(check=models.Q(amount__gt=0), name="chk_ledger_amount"),
            models.CheckConstraint(check=models.Q(currency="INR"), name="chk_ledger_currency"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError(_IMMUTABLE)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError(_NO_DELETE)


class ReconciliationRun(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    status = models.CharField(max_length=16, default="RUNNING")
    accounts_checked = models.IntegerField(default=0)
    mismatch_count = models.IntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "reconciliation_runs"
        indexes = [
            models.Index(fields=["started_at"], name="idx_recon_started"),
        ]
        constraints = [
            models.CheckConstraint(
                check=models.Q(status__in=RECON_STATUSES), name="chk_recon_status"
            ),
        ]


class ReconciliationMismatch(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    run = models.ForeignKey(
        ReconciliationRun,
        on_delete=models.RESTRICT,
        related_name="mismatches",
        db_column="run_id",
    )
    account = models.ForeignKey(
        "banking.Account",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="recon_mismatches",
        db_column="account_id",
    )
    transaction = models.ForeignKey(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="recon_mismatches",
        db_column="transaction_id",
    )
    kind = models.CharField(max_length=32)
    expected_json = models.JSONField(null=True, blank=True)
    actual_json = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "reconciliation_mismatches"
        indexes = [
            models.Index(fields=["run"], name="idx_rm_run"),
            models.Index(fields=["account"], name="idx_rm_account"),
        ]
        constraints = [
            models.CheckConstraint(check=models.Q(kind__in=RECON_KINDS), name="chk_rm_kind"),
        ]

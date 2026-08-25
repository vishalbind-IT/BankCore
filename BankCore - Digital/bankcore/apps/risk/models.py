from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.fields import UUID36Field, new_uuid

SEVERITIES = ("LOW", "MEDIUM", "HIGH")
STATUSES = ("OPEN", "ACKNOWLEDGED", "DISMISSED", "ESCALATED")


class RiskReview(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    rule_id = models.CharField(max_length=64)
    score = models.IntegerField()
    severity = models.CharField(max_length=16)
    reason = models.CharField(max_length=512)
    status = models.CharField(max_length=16, default="OPEN")
    transaction = models.ForeignKey(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="risk_reviews",
        db_column="transaction_id",
    )
    payment = models.ForeignKey(
        "payments.Payment",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="risk_reviews",
        db_column="payment_id",
    )
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="risk_reviews",
        db_column="customer_id",
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="risk_assigned",
        db_column="assigned_to_id",
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="risk_resolved",
        db_column="resolved_by_id",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "risk_reviews"
        indexes = [
            models.Index(fields=["status", "created_at"], name="idx_risk_status_created"),
            models.Index(fields=["transaction"], name="idx_risk_tx"),
            models.Index(fields=["customer"], name="idx_risk_customer"),
        ]
        constraints = [
            models.CheckConstraint(check=models.Q(severity__in=SEVERITIES), name="chk_risk_severity"),
            models.CheckConstraint(check=models.Q(status__in=STATUSES), name="chk_risk_status"),
            models.CheckConstraint(check=models.Q(score__gte=0, score__lte=100), name="chk_risk_score"),
        ]

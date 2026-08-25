from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.fields import UUID36Field, new_uuid


class Notification(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="notifications",
        db_column="user_id",
    )
    kind = models.CharField(max_length=32)
    title = models.CharField(max_length=120)
    body = models.CharField(max_length=512)
    read_at = models.DateTimeField(null=True, blank=True)
    related_transaction = models.ForeignKey(
        "transactions.Transaction",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="notifications",
        db_column="related_transaction_id",
    )
    related_payment_id = models.CharField(max_length=36, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "notifications"
        indexes = [
            models.Index(fields=["user", "created_at"], name="idx_notif_user_created"),
        ]

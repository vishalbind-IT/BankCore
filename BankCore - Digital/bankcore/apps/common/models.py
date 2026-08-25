"""Shared persistence. Event outbox is MySQL so Mongo downtime cannot lose audits."""
from __future__ import annotations

from django.db import models

from apps.common.fields import UUID36Field, new_uuid


class EventOutbox(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    event_id = UUID36Field(unique=True, default=new_uuid, editable=False)
    event_type = models.CharField(max_length=64, db_index=True)
    payload = models.JSONField()
    correlation_id = models.CharField(max_length=36, db_index=True)
    aggregate_type = models.CharField(max_length=32, null=True, blank=True)
    aggregate_id = models.CharField(max_length=36, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)
    attempts = models.IntegerField(default=0)
    last_error = models.CharField(max_length=500, null=True, blank=True)

    class Meta:
        db_table = "event_outbox"
        indexes = [
            models.Index(fields=["published_at", "created_at"], name="idx_outbox_unpublished"),
        ]

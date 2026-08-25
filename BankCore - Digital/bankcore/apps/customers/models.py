from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.fields import UUID36Field, new_uuid

STATUS = ("ACTIVE", "SUSPENDED", "CLOSED")
KYC_STATUS = ("PENDING", "SUBMITTED", "VERIFIED", "REJECTED")
DOC_TYPES = ("PAN", "AADHAAR", "PASSPORT", "OTHER")


class Customer(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="customer",
        db_column="user_id",
    )
    full_name = models.CharField(max_length=120)
    date_of_birth = models.DateField()
    address_line1 = models.CharField(max_length=128)
    address_line2 = models.CharField(max_length=128, null=True, blank=True)
    city = models.CharField(max_length=64)
    state = models.CharField(max_length=64)
    postal_code = models.CharField(max_length=16)
    country = models.CharField(max_length=2, default="IN")
    status = models.CharField(max_length=16, default="ACTIVE")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "customers"
        constraints = [
            models.CheckConstraint(
                check=models.Q(status__in=STATUS), name="chk_customers_status"
            )
        ]

    def is_transactable(self) -> bool:
        return self.status == "ACTIVE"


class KycRecord(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    customer = models.ForeignKey(
        Customer, on_delete=models.RESTRICT, related_name="kyc_records", db_column="customer_id"
    )
    document_type = models.CharField(max_length=16)
    document_last4 = models.CharField(max_length=4)
    document_hash = models.CharField(max_length=64, null=True, blank=True)
    status = models.CharField(max_length=16, default="PENDING")
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="kyc_reviews",
        db_column="reviewed_by_id",
    )
    rejection_reason = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "kyc_records"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(status__in=KYC_STATUS), name="chk_kyc_status"
            ),
            models.CheckConstraint(
                check=models.Q(document_type__in=DOC_TYPES), name="chk_kyc_doc_type"
            ),
        ]

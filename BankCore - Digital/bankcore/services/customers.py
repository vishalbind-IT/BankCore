from __future__ import annotations

from datetime import date

from django.db import transaction
from django.utils import timezone as dj_tz

from apps.customers.models import Customer, KycRecord
from apps.identity.models import User
from domain.errors import DomainError, ErrorCode
from services.events import queue_event

MIN_AGE_YEARS = 18


def public_customer(customer: Customer) -> dict:
    latest = customer.kyc_records.order_by("-created_at").first()
    return {
        "id": str(customer.id),
        "user_id": str(customer.user_id),
        "full_name": customer.full_name,
        "date_of_birth": customer.date_of_birth.isoformat(),
        "address_line1": customer.address_line1,
        "address_line2": customer.address_line2,
        "city": customer.city,
        "state": customer.state,
        "postal_code": customer.postal_code,
        "country": customer.country,
        "status": customer.status,
        "kyc_status": latest.status if latest else None,
        "simulation": True,
    }


def public_kyc(record: KycRecord) -> dict:
    return {
        "id": str(record.id),
        "customer_id": str(record.customer_id),
        "document_type": record.document_type,
        "document_last4": record.document_last4,
        "status": record.status,
        "submitted_at": record.submitted_at.isoformat() if record.submitted_at else None,
        "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
        "rejection_reason": record.rejection_reason,
        "simulation": True,
    }


def get_customer(user: User) -> Customer | None:
    return Customer.objects.filter(user=user).first()


def require_customer(user: User) -> Customer:
    customer = get_customer(user)
    if customer is None:
        raise DomainError(ErrorCode.PROFILE_REQUIRED, "Create a customer profile first.")
    return customer


def _age_ok(dob: date) -> bool:
    today = date.today()
    years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return years >= MIN_AGE_YEARS


def upsert_profile(user: User, data: dict) -> Customer:
    dob = data["date_of_birth"]
    if isinstance(dob, str):
        dob = date.fromisoformat(dob)
    if not _age_ok(dob):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Customer must be at least 18 years old.")
    fields = {
        "full_name": data["full_name"].strip(),
        "date_of_birth": dob,
        "address_line1": data["address_line1"].strip(),
        "address_line2": (data.get("address_line2") or "").strip() or None,
        "city": data["city"].strip(),
        "state": data["state"].strip(),
        "postal_code": data["postal_code"].strip(),
        "country": (data.get("country") or "IN").strip().upper()[:2],
    }
    with transaction.atomic():
        customer = get_customer(user)
        created = customer is None
        if customer is None:
            customer = Customer.objects.create(user=user, **fields)
            queue_event(
                "CUSTOMER_CREATED",
                {"customer_id": str(customer.id), "user_id": str(user.id)},
                aggregate_type="customer",
                aggregate_id=str(customer.id),
            )
        else:
            if customer.status == "CLOSED":
                raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Closed profiles cannot be edited.")
            for k, v in fields.items():
                setattr(customer, k, v)
            customer.save()
            queue_event(
                "CUSTOMER_UPDATED",
                {"customer_id": str(customer.id)},
                aggregate_type="customer",
                aggregate_id=str(customer.id),
            )
    return customer


def set_customer_status(customer: Customer, status: str, actor: User) -> Customer:
    if status not in ("ACTIVE", "SUSPENDED", "CLOSED"):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Invalid customer status.")
    if customer.status == "CLOSED" and status != "CLOSED":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Closed customers cannot be reopened in v1.")
    customer.status = status
    customer.save(update_fields=["status", "updated_at"])
    queue_event(
        f"CUSTOMER_{status}",
        {"customer_id": str(customer.id), "actor_user_id": str(actor.id)},
        aggregate_type="customer",
        aggregate_id=str(customer.id),
    )
    return customer


def submit_kyc(user: User, *, document_type: str, document_ref: str) -> KycRecord:
    customer = require_customer(user)
    if customer.status != "ACTIVE":
        raise DomainError(ErrorCode.CUSTOMER_SUSPENDED, "Customer is not active.")
    document_type = document_type.upper()
    if document_type not in ("PAN", "AADHAAR", "PASSPORT", "OTHER"):
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Invalid document type.")
    ref = document_ref.strip()
    if len(ref) < 4:
        raise DomainError(ErrorCode.VALIDATION_ERROR, "Document reference is too short.")
    open_row = customer.kyc_records.filter(status__in=["SUBMITTED", "VERIFIED"]).first()
    if open_row:
        raise DomainError(
            ErrorCode.INVALID_STATE_TRANSITION,
            "A KYC record is already submitted or verified.",
        )
    import hashlib

    digest = hashlib.sha256(f"{document_type}:{ref.upper()}".encode()).hexdigest()
    last4 = ref[-4:].upper()
    now = dj_tz.now()
    record = KycRecord.objects.create(
        customer=customer,
        document_type=document_type,
        document_last4=last4,
        document_hash=digest,
        status="SUBMITTED",
        submitted_at=now,
    )
    queue_event(
        "KYC_SUBMITTED",
        {"kyc_id": str(record.id), "customer_id": str(customer.id), "document_type": document_type},
        aggregate_type="kyc",
        aggregate_id=str(record.id),
    )
    return record


def review_kyc(record: KycRecord, *, actor: User, approve: bool, reason: str | None) -> KycRecord:
    if record.status != "SUBMITTED":
        raise DomainError(ErrorCode.INVALID_STATE_TRANSITION, "Only SUBMITTED KYC can be reviewed.")
    record.reviewed_at = dj_tz.now()
    record.reviewed_by = actor
    if approve:
        record.status = "VERIFIED"
        record.rejection_reason = None
        event = "KYC_VERIFIED"
    else:
        if not reason:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Rejection reason is required.")
        record.status = "REJECTED"
        record.rejection_reason = reason[:255]
        event = "KYC_REJECTED"
    record.save()
    queue_event(
        event,
        {"kyc_id": str(record.id), "customer_id": str(record.customer_id), "actor_user_id": str(actor.id)},
        aggregate_type="kyc",
        aggregate_id=str(record.id),
    )
    return record


def latest_verified(customer: Customer) -> KycRecord | None:
    return customer.kyc_records.filter(status="VERIFIED").order_by("-reviewed_at").first()

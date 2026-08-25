"""Payment-facing FastAPI facade. Sync def + Django ORM (contract 2.4). Simulation only."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from apps.identity.constants import PERM_PAYMENTS_COLLECT, PERM_PAYMENTS_REFUND, PERM_PAYMENTS_SEND
from gateway.deps import current_user, django_connection, idempotency_key, require_permission
from gateway.schemas.payments import (
    AcceptCollectIn,
    CollectIn,
    PaymentListOut,
    PaymentOut,
    QrIn,
    QrOut,
    RefundIn,
    SendPaymentIn,
    VpaResolveOut,
)

router = APIRouter(tags=["payments"])


def _money_rate(user) -> None:
    from django.conf import settings
    from services.rate_limit import enforce_rate_limit

    limit, window = getattr(settings, "AUTH_MONEY_RATE", (30, 60))
    enforce_rate_limit(f"rl:money:{user.id}", limit, window)


def _vpa_rate(user) -> None:
    from django.conf import settings
    from services.rate_limit import enforce_rate_limit

    limit, window = getattr(settings, "AUTH_VPA_RATE", (20, 60))
    enforce_rate_limit(f"rl:vpa:{user.id}", limit, window)


def _result(result: dict) -> JSONResponse:
    return JSONResponse(result["body"], status_code=result["status"])


@router.post(
    "/payments",
    response_model=PaymentOut,
    dependencies=[Depends(django_connection)],
    summary="Send a UPI-style payment (VPA or QR)",
)
def send_payment(
    request: Request,
    body: SendPaymentIn,
    user=Depends(require_permission(PERM_PAYMENTS_SEND)),
    key: str = Depends(idempotency_key),
):
    from services.payments import send_payment as do_send

    _money_rate(user)
    return _result(
        do_send(
            actor=user,
            amount=body.amount,
            idempotency_key=key,
            request_path=str(request.url.path),
            payer_vpa=body.payer_vpa,
            payer_account_id=body.payer_account_id,
            payee_vpa=body.payee_vpa,
            qr_payload=body.qr_payload,
            note=body.note,
        )
    )


@router.get(
    "/payments",
    response_model=PaymentListOut,
    dependencies=[Depends(django_connection)],
    summary="List own UPI-style payments / collect inbox",
)
def list_payments(
    user=Depends(current_user),
    status: str | None = None,
    kind: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    from services.payments import list_visible_payments

    rows = list_visible_payments(user, status=status, kind=kind, limit=limit, offset=offset)
    return {"results": rows, "simulation": True}


@router.get(
    "/payments/{payment_id}",
    response_model=PaymentOut,
    dependencies=[Depends(django_connection)],
    summary="Get one payment (owner or counterparty only)",
)
def get_payment(payment_id: str, user=Depends(current_user)):
    from services.payments import get_visible_payment, public_payment

    return public_payment(get_visible_payment(user, payment_id))


@router.post(
    "/payments/{payment_id}/refund",
    response_model=PaymentOut,
    dependencies=[Depends(django_connection)],
    summary="Refund a successful outbound payment",
)
def refund_payment(
    request: Request,
    payment_id: str,
    user=Depends(require_permission(PERM_PAYMENTS_REFUND)),
    key: str = Depends(idempotency_key),
    body: RefundIn | None = None,
):
    from services.payments import refund_payment as do_refund

    _money_rate(user)
    return _result(
        do_refund(
            actor=user,
            payment_id=payment_id,
            idempotency_key=key,
            request_path=str(request.url.path),
            note=body.note if body else None,
        )
    )


@router.post(
    "/collect",
    response_model=PaymentOut,
    dependencies=[Depends(django_connection)],
    summary="Create a collect request (INITIATED, no ledger)",
)
def create_collect(
    request: Request,
    body: CollectIn,
    user=Depends(require_permission(PERM_PAYMENTS_COLLECT)),
    key: str = Depends(idempotency_key),
):
    from services.payments import create_collect as do_collect

    _money_rate(user)
    return _result(
        do_collect(
            actor=user,
            amount=body.amount,
            idempotency_key=key,
            request_path=str(request.url.path),
            requester_vpa=body.requester_vpa,
            requester_account_id=body.requester_account_id,
            payer_vpa=body.payer_vpa,
            payer_account_id=body.payer_account_id,
            note=body.note,
            expires_in_seconds=body.expires_in_seconds,
        )
    )


@router.post(
    "/collect/{payment_id}/accept",
    response_model=PaymentOut,
    dependencies=[Depends(django_connection)],
    summary="Accept a collect (UPI_COLLECT_FULFILL through the engine)",
)
def accept_collect(
    request: Request,
    payment_id: str,
    user=Depends(require_permission(PERM_PAYMENTS_COLLECT)),
    key: str = Depends(idempotency_key),
    body: AcceptCollectIn | None = None,
):
    from services.payments import accept_collect as do_accept

    _money_rate(user)
    return _result(
        do_accept(
            actor=user,
            payment_id=payment_id,
            idempotency_key=key,
            request_path=str(request.url.path),
            payer_account_id=body.payer_account_id if body else None,
            payer_vpa=body.payer_vpa if body else None,
        )
    )


@router.post(
    "/collect/{payment_id}/reject",
    response_model=PaymentOut,
    dependencies=[Depends(django_connection)],
    summary="Reject a collect (INITIATED → FAILED, no money)",
)
def reject_collect(
    payment_id: str,
    user=Depends(require_permission(PERM_PAYMENTS_COLLECT)),
):
    from services.payments import reject_collect as do_reject

    return do_reject(actor=user, payment_id=payment_id)


@router.post(
    "/qr",
    response_model=QrOut,
    dependencies=[Depends(django_connection)],
    summary="HMAC-signed QR payload + PNG (not stored)",
)
def generate_qr(body: QrIn, user=Depends(current_user)):
    from services.qr import generate_qr as do_qr

    return do_qr(
        actor=user,
        vpa=body.vpa,
        amount=body.amount,
        expires_in_seconds=body.expires_in_seconds,
    )


@router.get(
    "/vpa/{vpa:path}",
    response_model=VpaResolveOut,
    dependencies=[Depends(django_connection)],
    summary="Resolve a VPA to a masked payee name (rate-limited)",
)
def resolve_vpa(vpa: str, user=Depends(current_user)):
    from services.upi import public_vpa_resolve

    _vpa_rate(user)
    return public_vpa_resolve(vpa)

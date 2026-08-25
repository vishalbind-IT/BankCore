from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import HasPermission
from apps.identity.constants import PERM_LEDGER_ANY, PERM_PAYMENTS_REVERSE
from apps.payments.models import Payment
from apps.payments.serializers import CreateUpiSerializer, ReverseSerializer
from domain.errors import DomainError, ErrorCode
from services.payments import reverse_payment
from services.rate_limit import enforce_rate_limit
from services.upi import (
    create_upi_id,
    deactivate_upi_id,
    get_upi_id,
    list_upi_ids,
    public_upi,
    set_primary_upi_id,
)


def _idempotency_key(request) -> str:
    key = request.headers.get("Idempotency-Key") or request.META.get("HTTP_IDEMPOTENCY_KEY")
    if not key:
        raise DomainError(ErrorCode.IDEMPOTENCY_KEY_REQUIRED, "Idempotency-Key header is required.")
    return key.strip()


def _money_rate(request) -> None:
    from django.conf import settings

    limit, window = getattr(settings, "AUTH_MONEY_RATE", (30, 60))
    enforce_rate_limit(f"rl:money:{request.user.id}", limit, window)


class UpiIdCollectionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = list_upi_ids(request.user)
        return Response({"results": [public_upi(r) for r in rows], "simulation": True})

    def post(self, request):
        ser = CreateUpiSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        row = create_upi_id(
            request.user,
            account_id=data["account_id"],
            handle=data.get("handle") or None,
            vpa=data.get("vpa") or None,
            is_primary=bool(data.get("is_primary")),
        )
        return Response(public_upi(row), status=201)


class UpiIdDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, upi_id: str):
        return Response(public_upi(get_upi_id(request.user, upi_id)))


class UpiIdDeactivateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, upi_id: str):
        row = deactivate_upi_id(request.user, upi_id)
        return Response(public_upi(row))


class UpiIdPrimaryView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, upi_id: str):
        row = set_primary_upi_id(request.user, upi_id)
        return Response(public_upi(row))


class StaffPaymentListView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_LEDGER_ANY

    def get(self, request):
        qs = Payment.objects.select_related("transaction").order_by("-created_at")
        status = request.query_params.get("status")
        kind = request.query_params.get("kind")
        if status:
            qs = qs.filter(status=status)
        if kind:
            qs = qs.filter(kind=kind)
        rows = qs[:100]
        return Response(
            {"results": [p.public_dict() for p in rows], "simulation": True}
        )


class StaffReverseView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_PAYMENTS_REVERSE

    def post(self, request, payment_id: str):
        _money_rate(request)
        ser = ReverseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = reverse_payment(
            actor=request.user,
            payment_id=payment_id,
            idempotency_key=_idempotency_key(request),
            request_path=request.path,
            reason=ser.validated_data["reason"],
        )
        return Response(result["body"], status=result["status"])

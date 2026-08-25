from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import HasPermission
from apps.customers.models import Customer, KycRecord
from apps.customers.serializers import KycRejectSerializer, KycSubmitSerializer, ProfileSerializer
from apps.identity.constants import PERM_KYC_REVIEW, PERM_KYC_SUBMIT, PERM_PROFILE_ANY, PERM_PROFILE_OWN
from domain.errors import DomainError, ErrorCode
from services.customers import (
    get_customer,
    public_customer,
    public_kyc,
    require_customer,
    review_kyc,
    set_customer_status,
    submit_kyc,
    upsert_profile,
)
from services.rbac import has_permission


class ProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not has_permission(request.user, PERM_PROFILE_OWN):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        customer = get_customer(request.user)
        if customer is None:
            raise DomainError(ErrorCode.NOT_FOUND, "Profile not found.")
        return Response(public_customer(customer))

    def put(self, request):
        ser = ProfileSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        customer = upsert_profile(request.user, ser.validated_data)
        return Response(public_customer(customer))


class KycCollectionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        customer = require_customer(request.user)
        rows = customer.kyc_records.all()[:50]
        return Response({"results": [public_kyc(r) for r in rows], "simulation": True})

    def post(self, request):
        if not has_permission(request.user, PERM_KYC_SUBMIT):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        ser = KycSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        record = submit_kyc(
            request.user,
            document_type=ser.validated_data["document_type"],
            document_ref=ser.validated_data["document_ref"],
        )
        return Response(public_kyc(record), status=201)


class KycDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, kyc_id: str):
        try:
            record = KycRecord.objects.select_related("customer").get(pk=kyc_id)
        except KycRecord.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        own = record.customer.user_id == request.user.id
        if not own and not has_permission(request.user, PERM_KYC_REVIEW):
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        return Response(public_kyc(record))


class StaffCustomerListView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_PROFILE_ANY

    def get(self, request):
        rows = Customer.objects.select_related("user").order_by("-created_at")[:100]
        return Response({"results": [public_customer(c) for c in rows], "simulation": True})


class StaffCustomerDetailView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_PROFILE_ANY

    def get(self, request, customer_id: str):
        try:
            customer = Customer.objects.get(pk=customer_id)
        except Customer.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        return Response(public_customer(customer))


class StaffCustomerStatusView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_PROFILE_ANY

    def post(self, request, customer_id: str, action: str):
        mapping = {"suspend": "SUSPENDED", "activate": "ACTIVE", "close": "CLOSED"}
        if action not in mapping:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        try:
            customer = Customer.objects.get(pk=customer_id)
        except Customer.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        customer = set_customer_status(customer, mapping[action], request.user)
        return Response(public_customer(customer))


class StaffKycQueueView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_KYC_REVIEW

    def get(self, request):
        status = request.query_params.get("status", "SUBMITTED")
        rows = KycRecord.objects.filter(status=status).select_related("customer")[:100]
        return Response({"results": [public_kyc(r) for r in rows], "simulation": True})


class StaffKycReviewView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_KYC_REVIEW

    def post(self, request, kyc_id: str, action: str):
        try:
            record = KycRecord.objects.select_related("customer").get(pk=kyc_id)
        except KycRecord.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        if action == "approve":
            record = review_kyc(record, actor=request.user, approve=True, reason=None)
        elif action == "reject":
            ser = KycRejectSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            record = review_kyc(
                record, actor=request.user, approve=False, reason=ser.validated_data["reason"]
            )
        else:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        return Response(public_kyc(record))

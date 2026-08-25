from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import HasPermission
from apps.identity.constants import PERM_RISK_REVIEW
from apps.risk.serializers import ResolveReviewSerializer
from services.risk import get_review, list_reviews, public_review, resolve_review


class StaffRiskReviewListView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_RISK_REVIEW

    def get(self, request):
        try:
            limit = int(request.query_params.get("limit", 50))
            offset = int(request.query_params.get("offset", 0))
        except (TypeError, ValueError):
            limit, offset = 50, 0
        status = request.query_params.get("status")
        rows = list_reviews(status=status, limit=limit, offset=offset)
        return Response(
            {
                "results": [public_review(r) for r in rows],
                "auto_block": False,
                "simulation": True,
            }
        )


class StaffRiskReviewDetailView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_RISK_REVIEW

    def get(self, request, review_id: str):
        return Response(public_review(get_review(review_id)))


class StaffRiskReviewResolveView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_RISK_REVIEW

    def post(self, request, review_id: str):
        ser = ResolveReviewSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        row = resolve_review(
            get_review(review_id),
            actor=request.user,
            status=ser.validated_data["status"],
        )
        return Response(public_review(row))

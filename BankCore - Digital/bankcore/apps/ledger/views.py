from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import HasPermission
from apps.identity.constants import PERM_REPORTS_READ
from services.reconciliation import get_run, list_runs, public_run, reconcile


class StaffReconciliationView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_REPORTS_READ

    def get(self, request):
        try:
            limit = int(request.query_params.get("limit", 20))
            offset = int(request.query_params.get("offset", 0))
        except (TypeError, ValueError):
            limit, offset = 20, 0
        rows = list_runs(limit=limit, offset=offset)
        return Response(
            {"results": [public_run(r) for r in rows], "simulation": True}
        )

    def post(self, request):
        run = reconcile()
        return Response(public_run(run, include_mismatches=True), status=201)


class StaffReconciliationDetailView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_REPORTS_READ

    def get(self, request, run_id: str):
        run = get_run(run_id)
        return Response(public_run(run, include_mismatches=True))

from __future__ import annotations

from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.constants import PERM_NOTIF_OWN
from apps.notifications.models import Notification
from domain.errors import DomainError, ErrorCode
from services.rbac import has_permission


def public_notification(row: Notification) -> dict:
    return {
        "id": str(row.id),
        "kind": row.kind,
        "title": row.title,
        "body": row.body,
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "related_transaction_id": str(row.related_transaction_id) if row.related_transaction_id else None,
        "related_payment_id": row.related_payment_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "simulation": True,
    }


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not has_permission(request.user, PERM_NOTIF_OWN):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        qs = Notification.objects.filter(user=request.user).order_by("-created_at")
        unread = request.query_params.get("unread")
        if unread in {"1", "true", "yes"}:
            qs = qs.filter(read_at__isnull=True)
        rows = list(qs[:100])
        return Response(
            {
                "results": [public_notification(r) for r in rows],
                "unread_count": Notification.objects.filter(user=request.user, read_at__isnull=True).count(),
                "simulation": True,
            }
        )


class NotificationReadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, notification_id: str):
        if not has_permission(request.user, PERM_NOTIF_OWN):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        try:
            row = Notification.objects.get(pk=notification_id, user=request.user)
        except Notification.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        if row.read_at is None:
            row.read_at = timezone.now()
            row.save(update_fields=["read_at"])
        return Response(public_notification(row))

from django.urls import path
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


@api_view(["GET"])
@permission_classes([AllowAny])
def api_root(request):
    return Response(
        {
            "name": "BankCore Core API",
            "version": "v1",
            "simulation": True,
            "message": "Educational simulation. Not a real bank or UPI network.",
            "correlation_id": getattr(request, "correlation_id", None),
        }
    )


urlpatterns = [
    path("", api_root, name="api-root"),
]

from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.common.health import liveness, readiness

handler404 = "apps.common.exceptions.django_404"
handler500 = "apps.common.exceptions.django_500"

urlpatterns = [
    path("health/", liveness, name="health"),
    path("health/ready/", readiness, name="health-ready"),
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
    path("api/v1/", include("apps.identity.urls")),
    path("api/v1/", include("apps.customers.urls")),
    path("api/v1/", include("apps.banking.urls")),
    path("api/v1/", include("apps.transactions.urls")),
    path("api/v1/", include("apps.payments.urls")),
    path("api/v1/", include("apps.notifications.urls")),
    path("api/v1/", include("apps.ledger.urls")),
    path("api/v1/", include("apps.risk.urls")),
    path("api/v1/", include("apps.common.api_urls")),
]

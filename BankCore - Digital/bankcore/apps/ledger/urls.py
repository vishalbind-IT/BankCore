from django.urls import path

from apps.ledger.views import StaffReconciliationDetailView, StaffReconciliationView

urlpatterns = [
    path("staff/reconciliation", StaffReconciliationView.as_view(), name="staff-reconciliation"),
    path(
        "staff/reconciliation/<str:run_id>",
        StaffReconciliationDetailView.as_view(),
        name="staff-reconciliation-detail",
    ),
]

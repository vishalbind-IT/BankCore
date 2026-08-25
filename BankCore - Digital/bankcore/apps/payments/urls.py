from django.urls import path

from apps.payments.views import (
    StaffPaymentListView,
    StaffReverseView,
    UpiIdCollectionView,
    UpiIdDeactivateView,
    UpiIdDetailView,
    UpiIdPrimaryView,
)

urlpatterns = [
    path("upi-ids", UpiIdCollectionView.as_view(), name="upi-ids"),
    path("upi-ids/<str:upi_id>", UpiIdDetailView.as_view(), name="upi-id-detail"),
    path("upi-ids/<str:upi_id>/deactivate", UpiIdDeactivateView.as_view(), name="upi-id-deactivate"),
    path("upi-ids/<str:upi_id>/primary", UpiIdPrimaryView.as_view(), name="upi-id-primary"),
    path("staff/payments", StaffPaymentListView.as_view(), name="staff-payments"),
    path("staff/payments/<str:payment_id>/reverse", StaffReverseView.as_view(), name="staff-payment-reverse"),
]

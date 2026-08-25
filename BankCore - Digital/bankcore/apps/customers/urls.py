from django.urls import path

from apps.customers.views import (
    KycCollectionView,
    KycDetailView,
    ProfileView,
    StaffCustomerDetailView,
    StaffCustomerListView,
    StaffCustomerStatusView,
    StaffKycQueueView,
    StaffKycReviewView,
)

urlpatterns = [
    path("customers/profile", ProfileView.as_view(), name="customer-profile"),
    path("kyc", KycCollectionView.as_view(), name="kyc-collection"),
    path("kyc/<str:kyc_id>", KycDetailView.as_view(), name="kyc-detail"),
    path("staff/customers", StaffCustomerListView.as_view(), name="staff-customers"),
    path("staff/customers/<str:customer_id>", StaffCustomerDetailView.as_view(), name="staff-customer"),
    path(
        "staff/customers/<str:customer_id>/<str:action>",
        StaffCustomerStatusView.as_view(),
        name="staff-customer-status",
    ),
    path("staff/kyc", StaffKycQueueView.as_view(), name="staff-kyc-queue"),
    path("staff/kyc/<str:kyc_id>/<str:action>", StaffKycReviewView.as_view(), name="staff-kyc-review"),
]

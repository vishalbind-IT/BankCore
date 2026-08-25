from django.urls import path

from apps.risk.views import (
    StaffRiskReviewDetailView,
    StaffRiskReviewListView,
    StaffRiskReviewResolveView,
)

urlpatterns = [
    path("staff/risk-reviews", StaffRiskReviewListView.as_view(), name="staff-risk-reviews"),
    path(
        "staff/risk-reviews/<str:review_id>",
        StaffRiskReviewDetailView.as_view(),
        name="staff-risk-review-detail",
    ),
    path(
        "staff/risk-reviews/<str:review_id>/resolve",
        StaffRiskReviewResolveView.as_view(),
        name="staff-risk-review-resolve",
    ),
]

from django.urls import path

from apps.banking.views import (
    AccountCollectionView,
    AccountDetailView,
    AccountTypeListView,
    StaffAccountListView,
    StaffCloseView,
    StaffFreezeView,
    StaffUnfreezeView,
)

urlpatterns = [
    path("account-types", AccountTypeListView.as_view(), name="account-types"),
    path("accounts", AccountCollectionView.as_view(), name="accounts"),
    path("accounts/<str:account_id>", AccountDetailView.as_view(), name="account-detail"),
    path("staff/accounts", StaffAccountListView.as_view(), name="staff-accounts"),
    path("staff/accounts/<str:account_id>/freeze", StaffFreezeView.as_view(), name="staff-freeze"),
    path("staff/accounts/<str:account_id>/unfreeze", StaffUnfreezeView.as_view(), name="staff-unfreeze"),
    path("staff/accounts/<str:account_id>/close", StaffCloseView.as_view(), name="staff-close"),
]

from django.urls import path

from apps.transactions.views import (
    BeneficiaryCollectionView,
    BeneficiaryDetailView,
    StaffDepositView,
    StatementView,
    TransactionDetailView,
    TransactionListView,
    TransferView,
    WithdrawalView,
)

urlpatterns = [
    path("staff/accounts/<str:account_id>/deposit", StaffDepositView.as_view(), name="staff-deposit"),
    path("withdrawals", WithdrawalView.as_view(), name="withdrawals"),
    path("transfers", TransferView.as_view(), name="transfers"),
    path("transactions", TransactionListView.as_view(), name="transactions"),
    path("transactions/<str:tx_id>", TransactionDetailView.as_view(), name="transaction-detail"),
    path("accounts/<str:account_id>/statement", StatementView.as_view(), name="account-statement"),
    path("beneficiaries", BeneficiaryCollectionView.as_view(), name="beneficiaries"),
    path("beneficiaries/<str:beneficiary_id>", BeneficiaryDetailView.as_view(), name="beneficiary-detail"),
]

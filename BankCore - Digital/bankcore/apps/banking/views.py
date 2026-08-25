from __future__ import annotations

from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.banking.models import Account, AccountType
from apps.banking.serializers import FreezeSerializer, OpenAccountSerializer
from apps.common.permissions import HasPermission
from apps.identity.constants import (
    PERM_ACCOUNT_ANY,
    PERM_ACCOUNT_CLOSE,
    PERM_ACCOUNT_FREEZE,
    PERM_ACCOUNT_OPEN,
    PERM_ACCOUNT_OWN,
)
from domain.errors import DomainError, ErrorCode
from services.accounts import (
    close_account,
    freeze_account,
    open_account,
    public_account,
    public_account_type,
    unfreeze_account,
    visible_accounts_for,
)
from services.rbac import has_permission


class AccountTypeListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        rows = AccountType.objects.filter(customer_openable=True).order_by("code")
        return Response({"results": [public_account_type(t) for t in rows], "simulation": True})


class AccountCollectionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not has_permission(request.user, PERM_ACCOUNT_OWN):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        rows = visible_accounts_for(request.user, staff=False)
        return Response({"results": [public_account(a) for a in rows], "simulation": True})

    def post(self, request):
        if not has_permission(request.user, PERM_ACCOUNT_OPEN):
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        if "balance" in request.data or "available_balance" in request.data:
            raise DomainError(ErrorCode.FORBIDDEN, "Balance cannot be set through this API.")
        ser = OpenAccountSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        account = open_account(request.user, ser.validated_data["type"])
        return Response(public_account(account), status=201)


class AccountDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, account_id: str):
        try:
            account = Account.objects.select_related("account_type", "customer").get(pk=account_id)
        except Account.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        if account.is_system:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        own = account.customer_id and account.customer.user_id == request.user.id
        if not own and not has_permission(request.user, PERM_ACCOUNT_ANY):
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        return Response(public_account(account))

    def patch(self, request, account_id: str):
        raise DomainError(ErrorCode.FORBIDDEN, "Account fields cannot be patched. Balance is not CRUD.")


class StaffAccountListView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_ACCOUNT_ANY

    def get(self, request):
        rows = visible_accounts_for(request.user, staff=True)
        return Response({"results": [public_account(a) for a in rows], "simulation": True})


class StaffFreezeView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_ACCOUNT_FREEZE

    def post(self, request, account_id: str):
        ser = FreezeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        account = _staff_account(account_id)
        account = freeze_account(account, actor=request.user, reason=ser.validated_data["reason"])
        return Response(public_account(account))


class StaffUnfreezeView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_ACCOUNT_FREEZE

    def post(self, request, account_id: str):
        account = _staff_account(account_id)
        account = unfreeze_account(account, actor=request.user)
        return Response(public_account(account))


class StaffCloseView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_ACCOUNT_CLOSE

    def post(self, request, account_id: str):
        account = _staff_account(account_id)
        account = close_account(account, actor=request.user)
        return Response(public_account(account))


def _staff_account(account_id: str) -> Account:
    try:
        account = Account.objects.select_related("account_type", "customer").get(pk=account_id)
    except Account.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
    if account.is_system:
        raise DomainError(ErrorCode.FORBIDDEN, "System accounts are not staff-operable this way.")
    return account

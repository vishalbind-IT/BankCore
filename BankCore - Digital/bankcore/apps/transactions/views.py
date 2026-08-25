from __future__ import annotations

from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.banking.models import Account
from apps.common.permissions import HasPermission
from apps.identity.constants import (
    PERM_ACCOUNT_FUND,
    PERM_LEDGER_ANY,
    PERM_LEDGER_OWN,
)
from apps.ledger.models import LedgerEntry
from apps.transactions.models import Transaction
from apps.transactions.serializers import (
    BeneficiarySerializer,
    DepositSerializer,
    TransferSerializer,
    WithdrawalSerializer,
)
from domain.errors import DomainError, ErrorCode
from domain.money import money, money_str
from services.beneficiaries import (
    add_beneficiary,
    deactivate_beneficiary,
    list_beneficiaries,
    public_beneficiary,
)
from services.rate_limit import client_ip, enforce_rate_limit
from services.rbac import has_permission
from services.transaction_engine import MoneyCommand, TransactionEngine, canonical_hash


def _idempotency_key(request) -> str:
    key = request.headers.get("Idempotency-Key") or request.META.get("HTTP_IDEMPOTENCY_KEY")
    if not key:
        raise DomainError(ErrorCode.IDEMPOTENCY_KEY_REQUIRED, "Idempotency-Key header is required.")
    return key.strip()


def _money_rate(request) -> None:
    from django.conf import settings

    limit, window = getattr(settings, "AUTH_MONEY_RATE", (30, 60))
    enforce_rate_limit(f"rl:money:{request.user.id}", limit, window)


def _hash(payload: dict) -> str:
    return canonical_hash(payload)


class StaffDepositView(APIView):
    permission_classes = [IsAuthenticated, HasPermission]
    required_permission = PERM_ACCOUNT_FUND

    def post(self, request, account_id: str):
        _money_rate(request)
        ser = DepositSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        payload = {"account_id": account_id, "amount": money_str(ser.validated_data["amount"])}
        result = TransactionEngine.execute(
            MoneyCommand(
                type="DEPOSIT",
                amount=money(ser.validated_data["amount"]),
                actor=request.user,
                destination_account_id=account_id,
                remark=ser.validated_data.get("remark") or None,
                idempotency_key=_idempotency_key(request),
                request_hash=_hash(payload),
                request_path=request.path,
            )
        )
        return Response(result["body"], status=result["status"])


class WithdrawalView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        _money_rate(request)
        ser = WithdrawalSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        payload = {
            "account_id": ser.validated_data["account_id"],
            "amount": money_str(ser.validated_data["amount"]),
        }
        result = TransactionEngine.execute(
            MoneyCommand(
                type="WITHDRAWAL",
                amount=money(ser.validated_data["amount"]),
                actor=request.user,
                source_account_id=ser.validated_data["account_id"],
                note=ser.validated_data.get("note") or None,
                idempotency_key=_idempotency_key(request),
                request_hash=_hash(payload),
                request_path=request.path,
            )
        )
        return Response(result["body"], status=result["status"])


class TransferView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        _money_rate(request)
        ser = TransferSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        dest_id = data.get("destination_account_id")
        dest_number = data.get("destination_account_number")
        if not dest_id and dest_number:
            try:
                dest_id = str(Account.objects.get(account_number=dest_number, is_system=False).id)
            except Account.DoesNotExist as exc:
                raise DomainError(ErrorCode.ACCOUNT_INVALID, "Destination account not found.") from exc
        if not dest_id:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Destination account is required.")
        payload = {
            "source_account_id": data["source_account_id"],
            "destination_account_id": dest_id,
            "amount": money_str(data["amount"]),
            "beneficiary_id": data.get("beneficiary_id"),
        }
        result = TransactionEngine.execute(
            MoneyCommand(
                type="TRANSFER",
                amount=money(data["amount"]),
                actor=request.user,
                source_account_id=data["source_account_id"],
                destination_account_id=dest_id,
                beneficiary_id=data.get("beneficiary_id"),
                note=data.get("note") or None,
                idempotency_key=_idempotency_key(request),
                request_hash=_hash(payload),
                request_path=request.path,
            )
        )
        return Response(result["body"], status=result["status"])


class TransactionListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Transaction.objects.select_related("source_account", "destination_account").order_by(
            "-posted_at"
        )
        if has_permission(request.user, PERM_LEDGER_ANY):
            pass
        elif has_permission(request.user, PERM_LEDGER_OWN):
            qs = qs.filter(
                Q(source_account__customer__user=request.user)
                | Q(destination_account__customer__user=request.user)
            )
        else:
            raise DomainError(ErrorCode.FORBIDDEN, "Permission denied.")
        account_id = request.query_params.get("account_id")
        if account_id:
            qs = qs.filter(Q(source_account_id=account_id) | Q(destination_account_id=account_id))
        rows = qs[:50]
        from services.transaction_engine import _public_tx

        return Response({"results": [_public_tx(tx) for tx in rows], "simulation": True})


class TransactionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, tx_id: str):
        try:
            tx = Transaction.objects.select_related(
                "source_account__customer", "destination_account__customer"
            ).get(pk=tx_id)
        except Transaction.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        own = (
            (tx.source_account.customer and tx.source_account.customer.user_id == request.user.id)
            or (
                tx.destination_account.customer
                and tx.destination_account.customer.user_id == request.user.id
            )
        )
        if not own and not has_permission(request.user, PERM_LEDGER_ANY):
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        from services.transaction_engine import _public_tx

        return Response(_public_tx(tx))


class StatementView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, account_id: str):
        try:
            account = Account.objects.select_related("customer").get(pk=account_id)
        except Account.DoesNotExist as exc:
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
        own = account.customer and account.customer.user_id == request.user.id
        if account.is_system or (not own and not has_permission(request.user, PERM_LEDGER_ANY)):
            raise DomainError(ErrorCode.NOT_FOUND, "Not found.")
        entries = (
            LedgerEntry.objects.filter(account=account)
            .select_related("transaction")
            .order_by("created_at")[:200]
        )
        return Response(
            {
                "account_id": str(account.id),
                "balance": money_str(account.balance),
                "entries": [
                    {
                        "id": str(e.id),
                        "direction": e.direction,
                        "amount": money_str(e.amount),
                        "balance_after": money_str(e.balance_after),
                        "transaction_id": str(e.transaction_id),
                        "reference": e.transaction.reference,
                        "type": e.transaction.type,
                        "created_at": e.created_at.isoformat(),
                    }
                    for e in entries
                ],
                "simulation": True,
            }
        )


class BeneficiaryCollectionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = list_beneficiaries(request.user)
        return Response({"results": [public_beneficiary(r) for r in rows], "simulation": True})

    def post(self, request):
        ser = BeneficiarySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        row = add_beneficiary(
            request.user,
            nickname=ser.validated_data["nickname"],
            account_number=ser.validated_data["account_number"],
        )
        return Response(public_beneficiary(row), status=201)


class BeneficiaryDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, beneficiary_id: str):
        deactivate_beneficiary(request.user, beneficiary_id)
        return Response({"status": "ok", "simulation": True})

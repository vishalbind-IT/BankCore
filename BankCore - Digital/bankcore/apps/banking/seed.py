from __future__ import annotations

from decimal import Decimal

from apps.banking.account_numbers import SYSTEM_ACCOUNT_NUMBER
from apps.banking.models import Account, AccountType

TYPE_IDS = {
    "SAVINGS": "00000000-0000-4000-8200-000000000001",
    "CURRENT": "00000000-0000-4000-8200-000000000002",
    "SYSTEM": "00000000-0000-4000-8200-000000000003",
}
SYSTEM_ACCOUNT_ID = "00000000-0000-4000-8300-000000000001"


def seed_banking() -> None:
    savings, _ = AccountType.objects.update_or_create(
        id=TYPE_IDS["SAVINGS"],
        defaults={
            "code": "SAVINGS",
            "name": "Savings",
            "min_balance": Decimal("0.00"),
            "daily_debit_limit": Decimal("100000.00"),
            "max_txn_amount": Decimal("50000.00"),
            "customer_openable": True,
        },
    )
    AccountType.objects.update_or_create(
        id=TYPE_IDS["CURRENT"],
        defaults={
            "code": "CURRENT",
            "name": "Current",
            "min_balance": Decimal("0.00"),
            "daily_debit_limit": Decimal("500000.00"),
            "max_txn_amount": Decimal("200000.00"),
            "customer_openable": True,
        },
    )
    system_type, _ = AccountType.objects.update_or_create(
        id=TYPE_IDS["SYSTEM"],
        defaults={
            "code": "SYSTEM",
            "name": "System",
            "min_balance": Decimal("0.00"),
            "daily_debit_limit": Decimal("9999999999999.99"),
            "max_txn_amount": Decimal("9999999999999.99"),
            "customer_openable": False,
        },
    )
    Account.objects.update_or_create(
        id=SYSTEM_ACCOUNT_ID,
        defaults={
            "customer": None,
            "account_type": system_type,
            "account_number": SYSTEM_ACCOUNT_NUMBER,
            "is_system": True,
            "status": "ACTIVE",
            "currency": "INR",
        },
    )

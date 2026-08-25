from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal

import pytest
from django.db import close_old_connections
from django.db.utils import OperationalError

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from apps.transactions.models import Transaction
from domain.errors import DomainError
from domain.money import money
from services.auth import register_user
from services.customers import submit_kyc, upsert_profile
from services.customers import review_kyc
from apps.customers.models import KycRecord
from services.accounts import open_account
from services.rbac import assign_role
from services.transaction_engine import MoneyCommand, TransactionEngine, canonical_hash


PROFILE = {
    "full_name": "Concurrent User",
    "date_of_birth": "1990-01-01",
    "address_line1": "1 Race St",
    "city": "Pune",
    "state": "MH",
    "postal_code": "411001",
}


@pytest.mark.django_db(transaction=True)
def test_concurrent_withdrawals_do_not_overdraw():
    seed_rbac()
    seed_banking()
    owner = register_user(email="race@example.com", password="CorrectHorse-Battery9")
    staff = register_user(email="race-staff@example.com", password="CorrectHorse-Battery9")
    assign_role(staff, ROLE_EMPLOYEE)
    upsert_profile(owner, PROFILE)
    rec = submit_kyc(owner, document_type="PAN", document_ref="RACE1234X")
    review_kyc(KycRecord.objects.get(pk=rec.id), actor=staff, approve=True, reason=None)
    account = open_account(owner, "SAVINGS")
    TransactionEngine.execute(
        MoneyCommand(
            type="DEPOSIT",
            amount=money("100.00"),
            actor=staff,
            destination_account_id=str(account.id),
            idempotency_key="race-dep",
            request_hash=canonical_hash({"amount": "100.00"}),
            request_path="/deposit",
        )
    )

    def withdraw(key: str):
        last: object = None
        for _ in range(12):
            close_old_connections()
            try:
                return TransactionEngine.execute(
                    MoneyCommand(
                        type="WITHDRAWAL",
                        amount=money("80.00"),
                        actor=owner,
                        source_account_id=str(account.id),
                        idempotency_key=key,
                        request_hash=canonical_hash({"amount": "80.00", "key": key}),
                        request_path="/withdrawals",
                    )
                )
            except DomainError as exc:
                return exc
            except OperationalError as exc:
                last = exc
                time.sleep(0.05)
            finally:
                close_old_connections()
        return last

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(withdraw, "w1"), pool.submit(withdraw, "w2")]
        results = [f.result() for f in as_completed(futures)]

    successes = [r for r in results if isinstance(r, dict)]
    failures = [r for r in results if isinstance(r, DomainError)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert failures[0].code == "INSUFFICIENT_BALANCE"
    account.refresh_from_db()
    assert account.balance == Decimal("20.00")
    posted = Transaction.objects.filter(type="WITHDRAWAL").count()
    assert posted == 1

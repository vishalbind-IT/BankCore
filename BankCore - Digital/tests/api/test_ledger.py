from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction as db_transaction
from django.test import Client

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.common.models import EventOutbox
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from apps.ledger.models import LedgerEntry, ReconciliationRun
from apps.transactions.models import Transaction
from services.auth import issue_token_pair, register_user
from services.rbac import assign_role
from services.reconciliation import collect_findings, reconcile

PASSWORD = "CorrectHorse-Battery9"
PROFILE = {
    "full_name": "Ledger Tester",
    "date_of_birth": "1990-12-10",
    "address_line1": "1 Algorithm Lane",
    "city": "Pune",
    "state": "MH",
    "postal_code": "411001",
}


@pytest.fixture
def catalog(db):
    seed_rbac()
    seed_banking()


def _json(client, method, path, payload=None, token=None, idem=None):
    kwargs = {"content_type": "application/json"}
    if token:
        kwargs["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    if idem:
        kwargs["HTTP_IDEMPOTENCY_KEY"] = idem
    if payload is not None:
        kwargs["data"] = json.dumps(payload)
    return getattr(client, method)(path, **kwargs)


def _token(email, role=None):
    user = register_user(email=email, password=PASSWORD)
    if role:
        assign_role(user, role)
    return user, issue_token_pair(user)["access_token"]


def _open_funded(client, email, amount="100.00"):
    user, token = _token(email)
    staff, staff_token = _token(email.replace("@", "+staff@"), ROLE_EMPLOYEE)
    assert _json(client, "put", "/api/v1/customers/profile", PROFILE, token).status_code == 200
    kyc = _json(client, "post", "/api/v1/kyc", {"document_type": "PAN", "document_ref": "ABCDE1234F"}, token)
    assert kyc.status_code == 201
    assert _json(client, "post", f"/api/v1/staff/kyc/{kyc.json()['id']}/approve", {}, staff_token).status_code == 200
    acc = _json(client, "post", "/api/v1/accounts", {"type": "SAVINGS"}, token).json()
    if Decimal(amount) > 0:
        dep = _json(
            client,
            "post",
            f"/api/v1/staff/accounts/{acc['id']}/deposit",
            {"amount": amount},
            staff_token,
            idem=f"dep-{email}-1",
        )
        assert dep.status_code == 201, dep.content
    return user, token, staff_token, acc["id"]


def _assert_i1_i2():
    for tx in Transaction.objects.all():
        legs = list(tx.ledger_entries.all())
        assert len(legs) == 2
        debit = next(x for x in legs if x.direction == "DEBIT")
        credit = next(x for x in legs if x.direction == "CREDIT")
        assert debit.amount == credit.amount == tx.amount
        assert debit.account_id != credit.account_id
    for account in Account.objects.all():
        credit = sum(
            (e.amount for e in account.ledger_entries.filter(direction="CREDIT")),
            Decimal("0.00"),
        )
        debit = sum(
            (e.amount for e in account.ledger_entries.filter(direction="DEBIT")),
            Decimal("0.00"),
        )
        assert account.balance == credit - debit


@pytest.mark.django_db
def test_invariants_after_deposit_transfer_withdraw(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "led1@example.com", "100.00")
    wd = _json(
        client,
        "post",
        "/api/v1/withdrawals",
        {"account_id": acc, "amount": "20.00"},
        token,
        idem="led-wd",
    )
    assert wd.status_code == 201, wd.content
    acc2 = _json(client, "post", "/api/v1/accounts", {"type": "CURRENT"}, token).json()
    tr = _json(
        client,
        "post",
        "/api/v1/transfers",
        {"source_account_id": acc, "destination_account_id": acc2["id"], "amount": "15.00"},
        token,
        idem="led-tr",
    )
    assert tr.status_code == 201, tr.content
    _assert_i1_i2()
    run = reconcile()
    assert run.status == "CLEAN"
    assert run.mismatch_count == 0
    assert Account.objects.get(pk=acc).balance == Decimal("65.00")


@pytest.mark.django_db
def test_staff_recon_api_and_customer_forbidden(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "ledapi@example.com", "10.00")
    denied = _json(client, "post", "/api/v1/staff/reconciliation", {}, token)
    assert denied.status_code == 403
    created = _json(client, "post", "/api/v1/staff/reconciliation", {}, staff)
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["status"] == "CLEAN"
    assert body["simulation"] is True
    listed = _json(client, "get", "/api/v1/staff/reconciliation", token=staff)
    assert listed.status_code == 200
    assert listed.json()["results"][0]["id"] == body["id"]
    detail = _json(client, "get", f"/api/v1/staff/reconciliation/{body['id']}", token=staff)
    assert detail.status_code == 200
    assert detail.json()["mismatch_count"] == 0


@pytest.mark.django_db
def test_balance_drift_is_reported_not_fixed(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "drift@example.com", "40.00")
    original = Account.objects.get(pk=acc).balance
    with connection.cursor() as cur:
        cur.execute("UPDATE accounts SET balance = %s WHERE id = %s", ["999.00", acc])
    drifted = Account.objects.get(pk=acc)
    assert drifted.balance == Decimal("999.00")
    run = reconcile()
    assert run.status == "MISMATCH"
    kinds = set(run.mismatches.values_list("kind", flat=True))
    assert "BALANCE_DRIFT" in kinds
    still = Account.objects.get(pk=acc)
    assert still.balance == Decimal("999.00")
    assert still.balance != original
    assert EventOutbox.objects.filter(event_type="RECONCILIATION_MISMATCH").exists()


@pytest.mark.django_db
def test_missing_and_unpaired_ledger(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "miss@example.com", "25.00")
    tx = Transaction.objects.filter(type="DEPOSIT").latest("posted_at")
    credit = LedgerEntry.objects.get(transaction=tx, direction="CREDIT")
    with connection.cursor() as cur:
        cur.execute("DELETE FROM ledger_entries WHERE id = %s", [credit.id])
    _n, findings = collect_findings()
    kinds = {f.kind for f in findings}
    assert "UNPAIRED" in kinds or "MISSING_LEDGER" in kinds
    run = reconcile()
    assert run.status == "MISMATCH"
    assert Transaction.objects.filter(pk=tx.id).exists()
    assert Account.objects.get(pk=acc).balance == Decimal("25.00")


@pytest.mark.django_db
def test_amount_mismatch_detected(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "amt@example.com", "12.00")
    tx = Transaction.objects.filter(type="DEPOSIT").latest("posted_at")
    debit = LedgerEntry.objects.get(transaction=tx, direction="DEBIT")
    with connection.cursor() as cur:
        cur.execute("UPDATE ledger_entries SET amount = %s WHERE id = %s", ["3.00", debit.id])
    run = reconcile()
    assert run.status == "MISMATCH"
    assert run.mismatches.filter(kind="AMOUNT").exists()
    # cached customer balance unchanged by recon
    assert Account.objects.get(pk=acc).balance == Decimal("12.00")


@pytest.mark.django_db
def test_ledger_orm_is_insert_only(catalog):
    client = Client()
    _open_funded(client, "imm@example.com", "5.00")
    entry = LedgerEntry.objects.first()
    assert entry is not None
    entry.amount = Decimal("1.00")
    with pytest.raises(ValueError, match="insert-only"):
        entry.save()
    with pytest.raises(ValueError, match="cannot be deleted"):
        entry.delete()
    with pytest.raises(ValueError, match="insert-only"):
        LedgerEntry.objects.filter(pk=entry.pk).update(amount=Decimal("1.00"))
    with pytest.raises(ValueError, match="cannot be deleted"):
        LedgerEntry.objects.filter(pk=entry.pk).delete()
    # unique (transaction, direction) still holds
    other = Account.objects.exclude(pk=entry.account_id).first()
    with pytest.raises(IntegrityError):
        with db_transaction.atomic():
            LedgerEntry.objects.create(
                transaction=entry.transaction,
                account=other,
                direction=entry.direction,
                amount=entry.amount,
                currency="INR",
                balance_after=entry.balance_after,
            )


@pytest.mark.django_db
def test_recon_does_not_write_ledger_or_balances_when_clean(catalog):
    client = Client()
    _open_funded(client, "clean@example.com", "8.00")
    before_ledger = LedgerEntry.objects.count()
    balances = list(Account.objects.order_by("id").values_list("id", "balance"))
    run = reconcile()
    assert run.status == "CLEAN"
    assert LedgerEntry.objects.count() == before_ledger
    after = list(Account.objects.order_by("id").values_list("id", "balance"))
    assert after == balances
    assert ReconciliationRun.objects.filter(pk=run.id).exists()

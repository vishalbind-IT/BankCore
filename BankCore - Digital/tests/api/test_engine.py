from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.test import Client

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from apps.ledger.models import LedgerEntry
from apps.transactions.models import Transaction
from services.auth import issue_token_pair, register_user
from services.rbac import assign_role

PASSWORD = "CorrectHorse-Battery9"
PROFILE = {
    "full_name": "Ada Lovelace",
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


@pytest.mark.django_db
def test_deposit_withdraw_transfer_ledger(catalog):
    client = Client()
    user_a, token_a, staff_a, acc_a = _open_funded(client, "e6a@example.com", "100.00")
    user_b, token_b, staff_b, acc_b = _open_funded(client, "e6b@example.com", "10.00")
    own = _json(client, "get", f"/api/v1/accounts/{acc_a}", token=token_a).json()
    assert own["balance"] == "100.00"

    wd = _json(
        client,
        "post",
        "/api/v1/withdrawals",
        {"account_id": acc_a, "amount": "20.00"},
        token_a,
        idem="wd-1",
    )
    assert wd.status_code == 201, wd.content

    # own-account second savings
    acc_a2 = _json(client, "post", "/api/v1/accounts", {"type": "CURRENT"}, token_a).json()
    tr = _json(
        client,
        "post",
        "/api/v1/transfers",
        {"source_account_id": acc_a, "destination_account_id": acc_a2["id"], "amount": "15.00"},
        token_a,
        idem="tr-own-1",
    )
    assert tr.status_code == 201, tr.content

    a = Account.objects.get(pk=acc_a)
    a2 = Account.objects.get(pk=acc_a2["id"])
    assert a.balance == Decimal("65.00")
    assert a2.balance == Decimal("15.00")

    for tx in Transaction.objects.all():
        legs = list(tx.ledger_entries.all())
        assert len(legs) == 2
        debit = next(x for x in legs if x.direction == "DEBIT")
        credit = next(x for x in legs if x.direction == "CREDIT")
        assert debit.amount == credit.amount == tx.amount

    stmt = _json(client, "get", f"/api/v1/accounts/{acc_a}/statement", token=token_a)
    assert stmt.status_code == 200
    assert stmt.json()["balance"] == "65.00"


@pytest.mark.django_db
def test_idempotent_deposit_and_conflict(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "idem@example.com", "50.00")
    first = _json(
        client, "post", f"/api/v1/staff/accounts/{acc}/deposit", {"amount": "5.00"}, staff, idem="same-key"
    )
    second = _json(
        client, "post", f"/api/v1/staff/accounts/{acc}/deposit", {"amount": "5.00"}, staff, idem="same-key"
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["reference"] == second.json()["reference"]
    clash = _json(
        client, "post", f"/api/v1/staff/accounts/{acc}/deposit", {"amount": "9.00"}, staff, idem="same-key"
    )
    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    acc_row = Account.objects.get(pk=acc)
    assert acc_row.balance == Decimal("55.00")


@pytest.mark.django_db
def test_insufficient_frozen_and_customer_cannot_deposit(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "fail6@example.com", "10.00")
    poor = _json(
        client,
        "post",
        "/api/v1/withdrawals",
        {"account_id": acc, "amount": "50.00"},
        token,
        idem="wd-poor",
    )
    assert poor.status_code == 422
    assert poor.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    assert Account.objects.get(pk=acc).balance == Decimal("10.00")

    _json(client, "post", f"/api/v1/staff/accounts/{acc}/freeze", {"reason": "hold"}, staff)
    frozen = _json(
        client,
        "post",
        "/api/v1/withdrawals",
        {"account_id": acc, "amount": "1.00"},
        token,
        idem="wd-frz",
    )
    assert frozen.status_code == 409
    assert frozen.json()["error"]["code"] == "ACCOUNT_FROZEN"

    denied = _json(
        client, "post", f"/api/v1/staff/accounts/{acc}/deposit", {"amount": "1.00"}, token, idem="dep-nope"
    )
    assert denied.status_code == 403


@pytest.mark.django_db
def test_transfer_requires_beneficiary_for_others(catalog):
    client = Client()
    _a, token_a, staff_a, acc_a = _open_funded(client, "bena@example.com", "40.00")
    _b, token_b, staff_b, acc_b = _open_funded(client, "benb@example.com", "0.00")
    dest_number = Account.objects.get(pk=acc_b).account_number
    missing = _json(
        client,
        "post",
        "/api/v1/transfers",
        {"source_account_id": acc_a, "destination_account_id": acc_b, "amount": "5.00"},
        token_a,
        idem="tr-no-ben",
    )
    assert missing.status_code == 400
    ben = _json(
        client,
        "post",
        "/api/v1/beneficiaries",
        {"nickname": "Bob", "account_number": dest_number},
        token_a,
    )
    assert ben.status_code == 201, ben.content
    ok = _json(
        client,
        "post",
        "/api/v1/transfers",
        {
            "source_account_id": acc_a,
            "destination_account_id": acc_b,
            "beneficiary_id": ben.json()["id"],
            "amount": "5.00",
        },
        token_a,
        idem="tr-ben",
    )
    assert ok.status_code == 201, ok.content
    assert Account.objects.get(pk=acc_a).balance == Decimal("35.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("5.00")


@pytest.mark.django_db
def test_missing_idempotency_key(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "noidem@example.com", "10.00")
    resp = _json(client, "post", "/api/v1/withdrawals", {"account_id": acc, "amount": "1.00"}, token)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

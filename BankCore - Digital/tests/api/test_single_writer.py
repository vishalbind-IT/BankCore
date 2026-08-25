"""Contract §17: gateway pay and Django transfer both call TransactionEngine.execute."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.test import Client
from fastapi.testclient import TestClient

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from apps.ledger.models import LedgerEntry
from apps.transactions.models import Transaction
from gateway.main import app
from services.auth import issue_token_pair, register_user
from services.rbac import assign_role
from services.transaction_engine import TransactionEngine

PASSWORD = "CorrectHorse-Battery9"
PROFILE = {
    "full_name": "Engine Probe",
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


@pytest.fixture
def gw():
    with TestClient(app) as client:
        yield client


def _json(client, method, path, payload=None, token=None, idem=None):
    kwargs = {"content_type": "application/json"}
    if token:
        kwargs["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    if idem:
        kwargs["HTTP_IDEMPOTENCY_KEY"] = idem
    if payload is not None:
        kwargs["data"] = json.dumps(payload)
    return getattr(client, method)(path, **kwargs)


def _open_funded(client, email, amount="80.00"):
    user = register_user(email=email, password=PASSWORD)
    staff = register_user(email=email.replace("@", "+staff@"), password=PASSWORD)
    assign_role(staff, ROLE_EMPLOYEE)
    token = issue_token_pair(user)["access_token"]
    staff_token = issue_token_pair(staff)["access_token"]
    assert _json(client, "put", "/api/v1/customers/profile", PROFILE, token).status_code == 200
    kyc = _json(client, "post", "/api/v1/kyc", {"document_type": "PAN", "document_ref": "ABCDE1234F"}, token)
    assert kyc.status_code == 201
    assert _json(client, "post", f"/api/v1/staff/kyc/{kyc.json()['id']}/approve", {}, staff_token).status_code == 200
    acc = _json(client, "post", "/api/v1/accounts", {"type": "SAVINGS"}, token).json()
    dep = _json(
        client,
        "post",
        f"/api/v1/staff/accounts/{acc['id']}/deposit",
        {"amount": amount},
        staff_token,
        idem=f"dep-{email}",
    )
    assert dep.status_code == 201, dep.content
    return token, acc["id"]


@pytest.mark.django_db(transaction=True)
def test_gateway_pay_and_django_transfer_use_transaction_engine(catalog, gw, monkeypatch):
    calls: list[str] = []
    original = TransactionEngine.execute

    def spy(command):
        calls.append(command.type)
        return original(command)

    monkeypatch.setattr(TransactionEngine, "execute", staticmethod(spy))

    client = Client()
    token_a, acc_a = _open_funded(client, "swa@example.com", "90.00")
    token_b, acc_b = _open_funded(client, "swb@example.com", "5.00")
    acc_a2 = _json(client, "post", "/api/v1/accounts", {"type": "CURRENT"}, token_a).json()
    vpa_a = _json(client, "post", "/api/v1/upi-ids", {"account_id": acc_a, "handle": "swa"}, token_a)
    vpa_b = _json(client, "post", "/api/v1/upi-ids", {"account_id": acc_b, "handle": "swb"}, token_b)
    assert vpa_a.status_code == 201 and vpa_b.status_code == 201

    calls.clear()
    tr = _json(
        client,
        "post",
        "/api/v1/transfers",
        {
            "source_account_id": acc_a,
            "destination_account_id": acc_a2["id"],
            "amount": "10.00",
        },
        token_a,
        idem="sw-tr",
    )
    assert tr.status_code == 201, tr.content
    assert calls == ["TRANSFER"]

    pay = gw.post(
        "/gateway/v1/payments",
        json={
            "payer_vpa": "swa@bankcore",
            "payee_vpa": "swb@bankcore",
            "amount": "12.00",
        },
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "sw-pay"},
    )
    assert pay.status_code == 201, pay.text
    assert "UPI_PAY" in calls
    assert "TRANSFER" in calls
    assert pay.json()["simulation"] is True

    assert Transaction.objects.filter(type="TRANSFER").exists()
    assert Transaction.objects.filter(type="UPI_PAY").exists()
    for tx in Transaction.objects.filter(type__in=("TRANSFER", "UPI_PAY")):
        legs = list(LedgerEntry.objects.filter(transaction=tx))
        assert len(legs) == 2
        assert {x.direction for x in legs} == {"DEBIT", "CREDIT"}

    assert Account.objects.get(pk=acc_a).balance == Decimal("68.00")
    assert Account.objects.get(pk=acc_a2["id"]).balance == Decimal("10.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("17.00")

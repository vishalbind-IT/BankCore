from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.test import Client, override_settings

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.common.models import EventOutbox
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from apps.risk.models import RiskReview
from apps.transactions.models import Transaction
from services.auth import issue_token_pair, register_user
from services.rbac import assign_role

PASSWORD = "CorrectHorse-Battery9"
PROFILE = {
    "full_name": "Risk User",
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


def _open_funded(client, email, amount="100.00"):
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
    return user, token, staff_token, acc["id"]


@override_settings(RISK_LARGE_MEDIUM="50.00", RISK_LARGE_HIGH="80.00")
@pytest.mark.django_db
def test_large_txn_opens_review_but_money_posts(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "risk1@example.com", "10.00")
    dep = _json(
        client,
        "post",
        f"/api/v1/staff/accounts/{acc}/deposit",
        {"amount": "60.00"},
        staff,
        idem="risk-large",
    )
    assert dep.status_code == 201
    assert Account.objects.get(pk=acc).balance == Decimal("70.00")
    assert Transaction.objects.filter(type="DEPOSIT", amount=Decimal("60.00")).exists()
    reviews = RiskReview.objects.filter(rule_id="LARGE_AMOUNT", status="OPEN")
    assert reviews.exists()
    row = reviews.latest("created_at")
    assert row.score >= 55
    assert "60.00" in row.reason or "60" in row.reason
    assert EventOutbox.objects.filter(event_type="FRAUD_FLAG").exists()
    acc_row = Account.objects.get(pk=acc)
    assert acc_row.status == "ACTIVE"


@override_settings(RISK_LARGE_MEDIUM="50.00", RISK_LARGE_HIGH="80.00")
@pytest.mark.django_db
def test_staff_queue_resolve_and_customer_forbidden(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "risk2@example.com", "10.00")
    assert (
        _json(
            client,
            "post",
            f"/api/v1/staff/accounts/{acc}/deposit",
            {"amount": "60.00"},
            staff,
            idem="risk-q",
        ).status_code
        == 201
    )
    denied = _json(client, "get", "/api/v1/staff/risk-reviews", token=token)
    assert denied.status_code == 403
    listed = _json(client, "get", "/api/v1/staff/risk-reviews?status=OPEN", token=staff)
    assert listed.status_code == 200
    assert listed.json()["auto_block"] is False
    assert listed.json()["simulation"] is True
    rid = listed.json()["results"][0]["id"]
    done = _json(
        client,
        "post",
        f"/api/v1/staff/risk-reviews/{rid}/resolve",
        {"status": "DISMISSED"},
        staff,
    )
    assert done.status_code == 200
    assert done.json()["status"] == "DISMISSED"
    assert Account.objects.get(pk=acc).status == "ACTIVE"


@override_settings(RISK_VELOCITY_COUNT=2, RISK_VELOCITY_MINUTES=60)
@pytest.mark.django_db
def test_velocity_does_not_block_second_withdraw(catalog):
    client = Client()
    _u, token, staff, acc = _open_funded(client, "risk3@example.com", "40.00")
    w1 = _json(
        client, "post", "/api/v1/withdrawals", {"account_id": acc, "amount": "5.00"}, token, idem="v1"
    )
    w2 = _json(
        client, "post", "/api/v1/withdrawals", {"account_id": acc, "amount": "5.00"}, token, idem="v2"
    )
    assert w1.status_code == 201 and w2.status_code == 201
    assert Account.objects.get(pk=acc).balance == Decimal("30.00")
    assert RiskReview.objects.filter(rule_id="VELOCITY", status="OPEN").exists()


@override_settings(RISK_AUTH_FAIL_COUNT=2, RISK_AUTH_FAIL_MINUTES=15)
@pytest.mark.django_db
def test_auth_failures_flag_without_extra_lock(catalog):
    client = Client()
    user = register_user(email="risk4@example.com", password=PASSWORD)
    token = issue_token_pair(user)["access_token"]
    assert _json(client, "put", "/api/v1/customers/profile", PROFILE, token).status_code == 200
    _json(client, "post", "/api/v1/auth/login", {"email": "risk4@example.com", "password": "Wrong-Pass9x"})
    _json(client, "post", "/api/v1/auth/login", {"email": "risk4@example.com", "password": "Wrong-Pass9x"})
    assert RiskReview.objects.filter(rule_id="AUTH_FAILURES").exists()
    ok = _json(client, "post", "/api/v1/auth/login", {"email": "risk4@example.com", "password": PASSWORD})
    assert ok.status_code == 200


@pytest.mark.django_db
def test_risk_evaluate_exception_does_not_fail_money(catalog, monkeypatch):
    from services import risk as risk_mod

    def boom(*args, **kwargs):
        raise RuntimeError("rules exploded")

    monkeypatch.setattr(risk_mod, "evaluate_transaction", boom)
    client = Client()
    _u, token, staff, acc = _open_funded(client, "risk5@example.com", "10.00")
    assert Account.objects.get(pk=acc).balance == Decimal("10.00")

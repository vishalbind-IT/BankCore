from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.test import Client

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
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


def _json(client: Client, method: str, path: str, payload=None, token=None):
    kwargs = {"content_type": "application/json"}
    if token:
        kwargs["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    if payload is not None:
        kwargs["data"] = json.dumps(payload)
    return getattr(client, method)(path, **kwargs)


def _token(email: str, role: str | None = None) -> tuple:
    user = register_user(email=email, password=PASSWORD)
    if role:
        assign_role(user, role)
    return user, issue_token_pair(user)["access_token"]


def _ready_customer(client: Client, email: str):
    user, token = _token(email)
    assert _json(client, "put", "/api/v1/customers/profile", PROFILE, token).status_code == 200
    kyc = _json(
        client,
        "post",
        "/api/v1/kyc",
        {"document_type": "PAN", "document_ref": "ABCDE1234F"},
        token,
    )
    assert kyc.status_code == 201
    return user, token, kyc.json()["id"]


@pytest.mark.django_db
def test_profile_kyc_open_account(catalog):
    client = Client()
    user, token, kyc_id = _ready_customer(client, "ada5@example.com")
    staff, staff_token = _token("emp5@example.com", ROLE_EMPLOYEE)
    approve = _json(client, "post", f"/api/v1/staff/kyc/{kyc_id}/approve", {}, staff_token)
    assert approve.status_code == 200
    assert approve.json()["status"] == "VERIFIED"
    rejected = _json(
        client, "post", "/api/v1/accounts", {"type": "SAVINGS", "balance": "9999.00"}, token
    )
    assert rejected.status_code == 403
    opened = _json(client, "post", "/api/v1/accounts", {"type": "SAVINGS"}, token)
    assert opened.status_code == 201, opened.content
    body = opened.json()
    assert body["balance"] == "0.00"
    assert body["available_balance"] == "0.00"
    assert body["type"] == "SAVINGS"
    assert len(body["account_number"]) == 12
    listed = _json(client, "get", "/api/v1/accounts", token=token)
    assert listed.status_code == 200
    assert listed.json()["results"][0]["id"] == body["id"]


@pytest.mark.django_db
def test_cannot_open_without_verified_kyc(catalog):
    client = Client()
    _user, token = _token("nokyc@example.com")
    _json(client, "put", "/api/v1/customers/profile", PROFILE, token)
    response = _json(client, "post", "/api/v1/accounts", {"type": "SAVINGS"}, token)
    assert response.status_code == 409
    assert response.json()["error"]["code"] in {"KYC_REQUIRED", "PROFILE_REQUIRED"}


@pytest.mark.django_db
def test_idor_and_no_balance_patch(catalog):
    client = Client()
    _a, token_a, kyc_a = _ready_customer(client, "a5@example.com")
    _b, token_b, kyc_b = _ready_customer(client, "b5@example.com")
    staff, staff_token = _token("staff5@example.com", ROLE_EMPLOYEE)
    _json(client, "post", f"/api/v1/staff/kyc/{kyc_a}/approve", {}, staff_token)
    _json(client, "post", f"/api/v1/staff/kyc/{kyc_b}/approve", {}, staff_token)
    acc_a = _json(client, "post", "/api/v1/accounts", {"type": "CURRENT"}, token_a).json()
    stolen = _json(client, "get", f"/api/v1/accounts/{acc_a['id']}", token=token_b)
    assert stolen.status_code == 404
    patched = _json(
        client, "patch", f"/api/v1/accounts/{acc_a['id']}", {"balance": "500.00"}, token_a
    )
    assert patched.status_code == 403
    freeze_denied = _json(
        client, "post", f"/api/v1/staff/accounts/{acc_a['id']}/freeze", {"reason": "x"}, token_a
    )
    assert freeze_denied.status_code == 403


@pytest.mark.django_db
def test_freeze_available_balance_and_close_rules(catalog):
    client = Client()
    _user, token, kyc_id = _ready_customer(client, "frz@example.com")
    staff, staff_token = _token("frzstaff@example.com", ROLE_EMPLOYEE)
    _json(client, "post", f"/api/v1/staff/kyc/{kyc_id}/approve", {}, staff_token)
    acc = _json(client, "post", "/api/v1/accounts", {"type": "SAVINGS"}, token).json()
    frozen = _json(
        client,
        "post",
        f"/api/v1/staff/accounts/{acc['id']}/freeze",
        {"reason": "simulated review"},
        staff_token,
    )
    assert frozen.status_code == 200
    assert frozen.json()["status"] == "FROZEN"
    assert frozen.json()["available_balance"] == "0.00"
    Account.objects.filter(pk=acc["id"]).update(balance=Decimal("10.00"))
    close_fail = _json(client, "post", f"/api/v1/staff/accounts/{acc['id']}/close", {}, staff_token)
    assert close_fail.status_code == 409
    assert close_fail.json()["error"]["code"] == "ACCOUNT_NOT_ZERO"
    Account.objects.filter(pk=acc["id"]).update(balance=Decimal("0.00"))
    closed = _json(client, "post", f"/api/v1/staff/accounts/{acc['id']}/close", {}, staff_token)
    assert closed.status_code == 200
    assert closed.json()["status"] == "CLOSED"


@pytest.mark.django_db
def test_system_account_hidden_and_kyc_idor(catalog):
    client = Client()
    _user, token, kyc_id = _ready_customer(client, "hid@example.com")
    other, other_token = _token("hid2@example.com")
    stolen_kyc = _json(client, "get", f"/api/v1/kyc/{kyc_id}", token=other_token)
    assert stolen_kyc.status_code == 404
    listed = _json(client, "get", "/api/v1/accounts", token=token)
    numbers = [row["account_number"] for row in listed.json()["results"]]
    assert "000000000001" not in numbers
    types = _json(client, "get", "/api/v1/account-types")
    codes = [row["code"] for row in types.json()["results"]]
    assert "SYSTEM" not in codes
    assert "SAVINGS" in codes

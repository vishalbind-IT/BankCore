from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.test import Client
from django.utils import timezone
from fastapi.testclient import TestClient

from apps.banking.models import Account
from apps.banking.seed import seed_banking
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from apps.ledger.models import LedgerEntry
from apps.payments.models import PAYMENT_STATUSES, Payment
from apps.transactions.models import Transaction
from gateway.main import app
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


def _gw(gw, method, path, token=None, payload=None, idem=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if idem:
        headers["Idempotency-Key"] = idem
    kwargs = {"headers": headers}
    if payload is not None:
        kwargs["json"] = payload
    return getattr(gw, method)(path, **kwargs)


def _token(email, role=None):
    user = register_user(email=email, password=PASSWORD)
    if role:
        assign_role(user, role)
    return user, issue_token_pair(user)["access_token"]


def _open_funded(client, email, amount="100.00", name=None):
    user, token = _token(email)
    staff, staff_token = _token(email.replace("@", "+staff@"), ROLE_EMPLOYEE)
    profile = dict(PROFILE)
    if name:
        profile["full_name"] = name
    assert _json(client, "put", "/api/v1/customers/profile", profile, token).status_code == 200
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


def _vpa(client, token, account_id, handle):
    resp = _json(client, "post", "/api/v1/upi-ids", {"account_id": account_id, "handle": handle}, token)
    assert resp.status_code == 201, resp.content
    return resp.json()


@pytest.mark.django_db
def test_upi_id_crud_and_uniqueness(catalog):
    client = Client()
    _u, token, _s, acc = _open_funded(client, "vpa1@example.com", "10.00")
    row = _vpa(client, token, acc, "Ada_Pay")
    assert row["vpa"] == "ada_pay@bankcore"
    assert row["is_primary"] is True
    assert row["simulation"] is True
    clash = _json(client, "post", "/api/v1/upi-ids", {"account_id": acc, "handle": "ada_pay"}, token)
    assert clash.status_code == 400
    bad = _json(client, "post", "/api/v1/upi-ids", {"account_id": acc, "handle": "ab"}, token)
    assert bad.status_code == 400
    listed = _json(client, "get", "/api/v1/upi-ids", token=token)
    assert listed.status_code == 200
    assert len(listed.json()["results"]) == 1
    off = _json(client, "post", f"/api/v1/upi-ids/{row['id']}/deactivate", {}, token)
    assert off.status_code == 200
    assert off.json()["status"] == "INACTIVE"


@pytest.mark.django_db(transaction=True)
def test_send_vpa_ledger_and_no_processing(catalog, gw):
    client = Client()
    _a, token_a, _sa, acc_a = _open_funded(client, "paya@example.com", "80.00", name="Alice Pay")
    _b, token_b, _sb, acc_b = _open_funded(client, "payb@example.com", "5.00", name="Bob Recv")
    _vpa(client, token_a, acc_a, "alice")
    _vpa(client, token_b, acc_b, "bob")

    sent = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {
            "payer_vpa": "alice@bankcore",
            "payee_vpa": "bob@bankcore",
            "amount": "25.00",
            "note": "lunch",
        },
        idem="pay-1",
    )
    assert sent.status_code == 201, sent.text
    body = sent.json()
    assert body["status"] == "SUCCESS"
    assert body["kind"] == "SEND"
    assert body["channel"] == "VPA"
    assert body["amount"] == "25.00"
    assert body["simulation"] is True
    assert body["reference"].startswith("TXN")
    assert Payment.objects.filter(status="PROCESSING").count() == 0
    assert set(Payment.objects.values_list("status", flat=True)).issubset(set(PAYMENT_STATUSES))

    assert Account.objects.get(pk=acc_a).balance == Decimal("55.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("30.00")
    tx = Transaction.objects.get(pk=body["transaction_id"])
    assert tx.type == "UPI_PAY"
    assert tx.status == "POSTED"
    legs = list(LedgerEntry.objects.filter(transaction=tx))
    assert len(legs) == 2
    assert {x.direction for x in legs} == {"DEBIT", "CREDIT"}
    assert legs[0].amount == legs[1].amount == Decimal("25.00")

    replay = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {
            "payer_vpa": "alice@bankcore",
            "payee_vpa": "bob@bankcore",
            "amount": "25.00",
            "note": "lunch",
        },
        idem="pay-1",
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == body["id"]
    assert Account.objects.get(pk=acc_a).balance == Decimal("55.00")

    clash = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {
            "payer_vpa": "alice@bankcore",
            "payee_vpa": "bob@bankcore",
            "amount": "1.00",
            "note": "lunch",
        },
        idem="pay-1",
    )
    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


@pytest.mark.django_db(transaction=True)
def test_self_pay_inactive_and_resolve_mask(catalog, gw):
    client = Client()
    _a, token_a, _sa, acc_a = _open_funded(client, "selfa@example.com", "40.00", name="Ada Lovelace")
    _b, token_b, _sb, acc_b = _open_funded(client, "selfb@example.com", "10.00", name="Bob Recv")
    va = _vpa(client, token_a, acc_a, "selfa")
    vb = _vpa(client, token_b, acc_b, "selfb")

    me = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "selfa@bankcore", "payee_vpa": "selfa@bankcore", "amount": "1.00"},
        idem="self-1",
    )
    assert me.status_code == 409
    assert me.json()["error"]["code"] == "SELF_PAYMENT_FORBIDDEN"

    _json(client, "post", f"/api/v1/upi-ids/{vb['id']}/deactivate", {}, token_b)
    gone = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "selfa@bankcore", "payee_vpa": "selfb@bankcore", "amount": "1.00"},
        idem="dead-1",
    )
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "VPA_NOT_FOUND"
    assert Payment.objects.filter(payer_vpa_normalized="selfa@bankcore", status="SUCCESS").count() == 0

    resolved = _gw(gw, "get", "/gateway/v1/vpa/selfa@bankcore", token_b)
    assert resolved.status_code == 200
    data = resolved.json()
    assert data["vpa"] == "selfa@bankcore"
    assert data["payee_name"] == "A***a"
    assert "account_number" not in data
    assert "account_id" not in data
    assert data["simulation"] is True

    anon = gw.get("/gateway/v1/vpa/selfa@bankcore")
    assert anon.status_code == 401

    missing = _gw(gw, "get", "/gateway/v1/vpa/nobody@bankcore", token_a)
    assert missing.status_code == 404


@pytest.mark.django_db(transaction=True)
def test_qr_pay_and_tamper(catalog, gw):
    client = Client()
    _a, token_a, _sa, acc_a = _open_funded(client, "qra@example.com", "50.00")
    _b, token_b, _sb, acc_b = _open_funded(client, "qrb@example.com", "0.00")
    _vpa(client, token_a, acc_a, "qra")
    _vpa(client, token_b, acc_b, "qrb")

    qr = _gw(gw, "post", "/gateway/v1/qr", token_b, {"vpa": "qrb@bankcore", "amount": "12.00"})
    assert qr.status_code == 200, qr.text
    payload = qr.json()["payload"]
    assert qr.json()["png_base64"]
    assert payload["sim"] is True

    paid = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "qra@bankcore", "qr_payload": payload, "amount": "12.00"},
        idem="qr-pay-1",
    )
    assert paid.status_code == 201, paid.text
    assert paid.json()["channel"] == "QR"
    assert paid.json()["status"] == "SUCCESS"
    assert Account.objects.get(pk=acc_a).balance == Decimal("38.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("12.00")

    mismatch = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "qra@bankcore", "qr_payload": payload, "amount": "1.00"},
        idem="qr-bad-amt",
    )
    assert mismatch.status_code == 400

    tampered = dict(payload)
    tampered["amount"] = "99.00"
    bad = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "qra@bankcore", "qr_payload": tampered, "amount": "99.00"},
        idem="qr-tamper",
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.django_db(transaction=True)
def test_collect_accept_reject_expiry_and_double_accept(catalog, gw):
    client = Client()
    _a, token_a, _sa, acc_a = _open_funded(client, "cola@example.com", "60.00")
    _b, token_b, _sb, acc_b = _open_funded(client, "colb@example.com", "0.00")
    _c, token_c, _sc, acc_c = _open_funded(client, "colc@example.com", "0.00")
    _vpa(client, token_a, acc_a, "cola")
    _vpa(client, token_b, acc_b, "colb")
    _vpa(client, token_c, acc_c, "colc")

    req = _gw(
        gw,
        "post",
        "/gateway/v1/collect",
        token_b,
        {
            "requester_vpa": "colb@bankcore",
            "payer_vpa": "cola@bankcore",
            "amount": "15.00",
            "expires_in_seconds": 900,
        },
        idem="col-1",
    )
    assert req.status_code == 201, req.text
    assert req.json()["status"] == "INITIATED"
    assert req.json()["kind"] == "COLLECT"
    assert Transaction.objects.filter(type="UPI_COLLECT_FULFILL").count() == 0
    assert Account.objects.get(pk=acc_a).balance == Decimal("60.00")

    pid = req.json()["id"]
    other = _gw(gw, "get", f"/gateway/v1/payments/{pid}", token_c)
    assert other.status_code == 404

    accepted = _gw(gw, "post", f"/gateway/v1/collect/{pid}/accept", token_a, {}, idem="acc-1")
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["status"] == "SUCCESS"
    assert Account.objects.get(pk=acc_a).balance == Decimal("45.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("15.00")
    assert Transaction.objects.filter(type="UPI_COLLECT_FULFILL").count() == 1

    again = _gw(gw, "post", f"/gateway/v1/collect/{pid}/accept", token_a, {}, idem="acc-2")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    req2 = _gw(
        gw,
        "post",
        "/gateway/v1/collect",
        token_b,
        {"requester_vpa": "colb@bankcore", "payer_vpa": "cola@bankcore", "amount": "3.00"},
        idem="col-2",
    )
    pid2 = req2.json()["id"]
    rejected = _gw(gw, "post", f"/gateway/v1/collect/{pid2}/reject", token_a)
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "FAILED"
    assert Account.objects.get(pk=acc_a).balance == Decimal("45.00")

    req3 = _gw(
        gw,
        "post",
        "/gateway/v1/collect",
        token_b,
        {"requester_vpa": "colb@bankcore", "payer_vpa": "cola@bankcore", "amount": "2.00"},
        idem="col-3",
    )
    p3 = Payment.objects.get(pk=req3.json()["id"])
    p3.expires_at = timezone.now() - timedelta(seconds=5)
    p3.save(update_fields=["expires_at", "updated_at"])
    from services.payments import expire_initiated_payments

    assert expire_initiated_payments() >= 1
    p3.refresh_from_db()
    assert p3.status == "EXPIRED"
    late = _gw(gw, "post", f"/gateway/v1/collect/{p3.id}/accept", token_a, {}, idem="acc-late")
    assert late.status_code == 409


@pytest.mark.django_db(transaction=True)
def test_refund_and_refund_requested_without_negative(catalog, gw):
    client = Client()
    _a, token_a, staff_a, acc_a = _open_funded(client, "rfa@example.com", "100.00")
    _b, token_b, staff_b, acc_b = _open_funded(client, "rfb@example.com", "0.00")
    _vpa(client, token_a, acc_a, "rfa")
    _vpa(client, token_b, acc_b, "rfb")

    sent = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "rfa@bankcore", "payee_vpa": "rfb@bankcore", "amount": "40.00"},
        idem="rf-send",
    )
    assert sent.status_code == 201, sent.text
    pid = sent.json()["id"]
    refunded = _gw(gw, "post", f"/gateway/v1/payments/{pid}/refund", token_a, {}, idem="rf-1")
    assert refunded.status_code == 201, refunded.text
    assert refunded.json()["status"] == "REFUNDED"
    assert Account.objects.get(pk=acc_a).balance == Decimal("100.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("0.00")
    assert Transaction.objects.filter(type="REFUND").count() == 1

    sent2 = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "rfa@bankcore", "payee_vpa": "rfb@bankcore", "amount": "30.00"},
        idem="rf-send-2",
    )
    pid2 = sent2.json()["id"]
    wd = _json(
        client,
        "post",
        "/api/v1/withdrawals",
        {"account_id": acc_b, "amount": "30.00"},
        token_b,
        idem="rf-wd",
    )
    assert wd.status_code == 201, wd.content
    parked = _gw(gw, "post", f"/gateway/v1/payments/{pid2}/refund", token_a, {}, idem="rf-park")
    assert parked.status_code == 200, parked.text
    assert parked.json()["status"] == "REFUND_REQUESTED"
    assert Account.objects.get(pk=acc_b).balance == Decimal("0.00")
    assert Account.objects.get(pk=acc_a).balance == Decimal("70.00")


@pytest.mark.django_db(transaction=True)
def test_staff_reverse_and_customer_forbidden(catalog, gw):
    client = Client()
    _a, token_a, staff_a, acc_a = _open_funded(client, "rva@example.com", "70.00")
    _b, token_b, staff_b, acc_b = _open_funded(client, "rvb@example.com", "0.00")
    _vpa(client, token_a, acc_a, "rva")
    _vpa(client, token_b, acc_b, "rvb")
    sent = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "rva@bankcore", "payee_vpa": "rvb@bankcore", "amount": "20.00"},
        idem="rv-send",
    )
    pid = sent.json()["id"]
    denied = _json(
        client,
        "post",
        f"/api/v1/staff/payments/{pid}/reverse",
        {"reason": "customer cannot"},
        token_a,
        idem="rv-nope",
    )
    assert denied.status_code == 403
    ok = _json(
        client,
        "post",
        f"/api/v1/staff/payments/{pid}/reverse",
        {"reason": "ops simulation"},
        staff_a,
        idem="rv-ok",
    )
    assert ok.status_code == 201, ok.content
    assert ok.json()["status"] == "REVERSED"
    assert Account.objects.get(pk=acc_a).balance == Decimal("70.00")
    assert Account.objects.get(pk=acc_b).balance == Decimal("0.00")
    assert Transaction.objects.filter(type="REVERSAL").count() == 1

    again = _json(
        client,
        "post",
        f"/api/v1/staff/payments/{pid}/reverse",
        {"reason": "again"},
        staff_a,
        idem="rv-again",
    )
    assert again.status_code == 409


@pytest.mark.django_db(transaction=True)
def test_send_requires_idempotency_key(catalog, gw):
    client = Client()
    _a, token_a, _sa, acc_a = _open_funded(client, "nokey@example.com", "10.00")
    _b, token_b, _sb, acc_b = _open_funded(client, "nokeyb@example.com", "0.00")
    _vpa(client, token_a, acc_a, "nokey")
    _vpa(client, token_b, acc_b, "nokeyb")
    resp = _gw(
        gw,
        "post",
        "/gateway/v1/payments",
        token_a,
        {"payer_vpa": "nokey@bankcore", "payee_vpa": "nokeyb@bankcore", "amount": "1.00"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

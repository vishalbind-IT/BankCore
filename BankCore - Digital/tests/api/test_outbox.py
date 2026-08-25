from __future__ import annotations

import json

import pytest
from django.test import Client

from apps.banking.seed import seed_banking
from apps.common.models import EventOutbox
from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.seed import seed_rbac
from services.auth import issue_token_pair, register_user
from services.events import publish_outbox, queue_event
from services.mongo import DuplicateEvent
from services.rbac import assign_role
from services.transaction_engine import MoneyCommand, TransactionEngine, canonical_hash
from domain.money import money

PASSWORD = "CorrectHorse-Battery9"
PROFILE = {
    "full_name": "Event User",
    "date_of_birth": "1990-12-10",
    "address_line1": "1 Algorithm Lane",
    "city": "Pune",
    "state": "MH",
    "postal_code": "411001",
}


class FakeSink:
    def __init__(self):
        self.docs: dict[tuple[str, str], dict] = {}
        self.fail = False

    def insert_event(self, collection: str, document: dict) -> None:
        if self.fail:
            raise RuntimeError("mongo down")
        key = (collection, document["_id"])
        if key in self.docs:
            raise DuplicateEvent()
        self.docs[key] = document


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


@pytest.mark.django_db
def test_queue_event_redacts_secrets(catalog):
    row = queue_event(
        "USER_REGISTERED",
        {"email": "x@example.com", "password": "hunter2", "jwt": "abc.def"},
        user_id="u1",
    )
    assert row.payload["password"] == "[redacted]"
    assert row.payload["jwt"] == "[redacted]"
    assert row.payload["email"] == "x@example.com"
    assert "hunter2" not in json.dumps(row.payload)


@pytest.mark.django_db
def test_publish_outbox_idempotent_and_failure(catalog):
    row = queue_event("TX_TRANSFER", {"amount": "1.00", "actor_user_id": "u1"}, user_id="u1")
    sink = FakeSink()
    assert publish_outbox(sink=sink) >= 1
    row.refresh_from_db()
    assert row.published_at is not None
    key = ("activity_logs", str(row.event_id))
    assert key in sink.docs
    doc = sink.docs[key]
    assert doc["event_id"] == str(row.event_id)
    assert doc["_id"] == str(row.event_id)
    assert doc["event_type"] == "TX_TRANSFER"
    assert doc["correlation_id"]
    assert doc["severity"] == "INFO"
    assert doc["user_id"] == "u1"
    assert "metadata" in doc
    assert doc["simulation"] is True

    # simulate worker retry of an already-inserted event_id
    EventOutbox.objects.filter(pk=row.pk).update(published_at=None)
    assert publish_outbox(sink=sink) >= 1
    row.refresh_from_db()
    assert row.published_at is not None

    failed = queue_event("TX_DEPOSIT", {"amount": "2.00"})
    sink.fail = True
    assert publish_outbox(sink=sink) == 0
    failed.refresh_from_db()
    assert failed.published_at is None
    assert failed.attempts >= 1
    assert failed.last_error


@pytest.mark.django_db
def test_login_and_http_go_to_outbox_not_mongo(catalog):
    client = Client()
    _json(client, "post", "/api/v1/auth/register", {"email": "ev@example.com", "password": PASSWORD})
    login = _json(
        client, "post", "/api/v1/auth/login", {"email": "ev@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200
    assert EventOutbox.objects.filter(event_type="LOGIN_SUCCESS").exists()
    assert EventOutbox.objects.filter(event_type="USER_REGISTERED").exists()
    bad = _json(
        client, "post", "/api/v1/auth/login", {"email": "ev@example.com", "password": "Wrong-Pass9x"}
    )
    assert bad.status_code == 401
    assert EventOutbox.objects.filter(event_type="LOGIN_FAILURE").exists()

    listed = EventOutbox.objects.filter(event_type="HTTP_REQUEST")
    assert listed.exists()
    api_row = listed.latest("created_at")
    assert api_row.payload["body"] == {"redacted": True}
    assert "password" not in api_row.payload
    health = _json(client, "get", "/health/")
    assert health.status_code == 200
    health_paths = {
        (r.payload or {}).get("path")
        for r in EventOutbox.objects.filter(event_type="HTTP_REQUEST")
    }
    assert "/health/" not in health_paths
    assert "/health" not in health_paths


@pytest.mark.django_db
def test_money_outbox_and_notification_event_without_mongo(catalog):
    client = Client()
    user = register_user(email="evpay@example.com", password=PASSWORD)
    staff = register_user(email="evpay-staff@example.com", password=PASSWORD)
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
        {"amount": "10.00", "password": "should-not-land"},
        staff_token,
        idem="ev-dep",
    )
    assert dep.status_code == 201, dep.content
    assert EventOutbox.objects.filter(event_type="TX_DEPOSIT").exists()
    assert EventOutbox.objects.filter(event_type="NOTIFICATION_CREATED").exists()
    tx_row = EventOutbox.objects.filter(event_type="TX_DEPOSIT").latest("created_at")
    assert "password" not in json.dumps(tx_row.payload)
    # engine does not publish to Mongo
    assert tx_row.published_at is None
    sink = FakeSink()
    n = publish_outbox(sink=sink)
    assert n >= 1
    notif_keys = [k for k in sink.docs if k[0] == "notification_events"]
    activity_keys = [k for k in sink.docs if k[0] == "activity_logs"]
    assert notif_keys
    assert any(sink.docs[k]["event_type"] == "TX_DEPOSIT" for k in activity_keys)


@pytest.mark.django_db
def test_engine_does_not_call_mongo_when_sink_would_fail(catalog):
    user = register_user(email="nomongo@example.com", password=PASSWORD)
    staff = register_user(email="nomongo-staff@example.com", password=PASSWORD)
    assign_role(staff, ROLE_EMPLOYEE)
    from services.customers import submit_kyc, upsert_profile, review_kyc
    from apps.customers.models import KycRecord
    from services.accounts import open_account

    upsert_profile(user, PROFILE)
    rec = submit_kyc(user, document_type="PAN", document_ref="NOMONGO1")
    review_kyc(KycRecord.objects.get(pk=rec.id), actor=staff, approve=True, reason=None)
    account = open_account(user, "SAVINGS")
    result = TransactionEngine.execute(
        MoneyCommand(
            type="DEPOSIT",
            amount=money("7.00"),
            actor=staff,
            destination_account_id=str(account.id),
            idempotency_key="no-mongo-dep",
            request_hash=canonical_hash({"amount": "7.00"}),
            request_path="/deposit",
        )
    )
    assert result["status"] == 201
    unpublished = EventOutbox.objects.filter(event_type="TX_DEPOSIT", published_at__isnull=True)
    assert unpublished.exists()

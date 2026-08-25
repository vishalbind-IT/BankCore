from __future__ import annotations

import json

import pytest
from django.test import Client

from apps.banking.seed import seed_banking
from apps.identity.seed import seed_rbac
from apps.notifications.models import Notification
from services.auth import issue_token_pair, register_user

PASSWORD = "CorrectHorse-Battery9"


@pytest.fixture
def catalog(db):
    seed_rbac()
    seed_banking()


def _json(client, method, path, payload=None, token=None):
    kwargs = {"content_type": "application/json"}
    if token:
        kwargs["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    if payload is not None:
        kwargs["data"] = json.dumps(payload)
    return getattr(client, method)(path, **kwargs)


@pytest.mark.django_db
def test_notification_inbox_and_idor(catalog):
    client = Client()
    a = register_user(email="na@example.com", password=PASSWORD)
    b = register_user(email="nb@example.com", password=PASSWORD)
    ta = issue_token_pair(a)["access_token"]
    tb = issue_token_pair(b)["access_token"]
    n = Notification.objects.create(user=a, kind="TEST", title="Hello", body="World")
    listed = _json(client, "get", "/api/v1/notifications", token=ta)
    assert listed.status_code == 200
    assert listed.json()["unread_count"] == 1
    assert listed.json()["results"][0]["title"] == "Hello"
    stolen = _json(client, "post", f"/api/v1/notifications/{n.id}/read", {}, tb)
    assert stolen.status_code == 404
    read = _json(client, "post", f"/api/v1/notifications/{n.id}/read", {}, ta)
    assert read.status_code == 200
    assert read.json()["read_at"]
    assert _json(client, "get", "/api/v1/notifications", token=ta).json()["unread_count"] == 0

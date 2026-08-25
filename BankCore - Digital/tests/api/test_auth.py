from __future__ import annotations

import json

import pytest
from django.test import Client, override_settings
from fastapi.testclient import TestClient

from apps.identity.constants import ROLE_CUSTOMER
from apps.identity.models import User
from apps.identity.seed import seed_rbac
from gateway.main import app as gateway_app
from services.auth import issue_token_pair, request_password_reset
from services.rbac import assign_role, user_role_codes

PASSWORD = "CorrectHorse-Battery9"


@pytest.fixture
def rbac(db):
    seed_rbac()


def _post(client: Client, path: str, payload: dict, **headers):
    return client.post(
        path,
        data=json.dumps(payload),
        content_type="application/json",
        **headers,
    )


def _register(client: Client, email: str, extra=None):
    payload = {"email": email, "password": PASSWORD}
    if extra:
        payload.update(extra)
    return _post(client, "/api/v1/auth/register", payload)


@pytest.mark.django_db
def test_register_login_me(rbac):
    client = Client()
    created = _register(client, "a@example.com")
    assert created.status_code == 201, created.content
    body = created.json()
    assert body["simulation"] is True
    assert "access_token" in body
    assert ROLE_CUSTOMER in body["user"]["roles"]
    assert "is_staff" not in body["user"]

    login = _post(client, "/api/v1/auth/login", {"email": "a@example.com", "password": PASSWORD})
    assert login.status_code == 200
    token = login.json()["access_token"]
    me = client.get("/api/v1/me", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"


@pytest.mark.django_db
def test_register_mass_assignment_ignored(rbac):
    client = Client()
    response = _register(
        client,
        "evil@example.com",
        extra={"is_staff": True, "is_superuser": True, "role": "admin", "roles": ["admin"]},
    )
    assert response.status_code == 201
    user = User.objects.get(email="evil@example.com")
    assert user.is_staff is False
    assert user.is_superuser is False
    assert user_role_codes(user) == [ROLE_CUSTOMER]


@pytest.mark.django_db
def test_me_patch_rejects_privileged_fields(rbac):
    client = Client()
    token = _register(client, "p@example.com").json()["access_token"]
    response = client.patch(
        "/api/v1/me",
        data=json.dumps({"is_staff": True, "role": "admin"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.django_db
def test_lockout_after_failures(rbac):
    client = Client()
    _register(client, "lock@example.com")
    with override_settings(AUTH_LOCKOUT_FAILURES=3, AUTH_LOGIN_RATE=(100, 60)):
        for _ in range(3):
            bad = _post(
                client,
                "/api/v1/auth/login",
                {"email": "lock@example.com", "password": "WrongPassw0rd!"},
            )
        assert bad.status_code == 403
        assert bad.json()["error"]["code"] == "ACCOUNT_LOCKED"
        still = _post(
            client,
            "/api/v1/auth/login",
            {"email": "lock@example.com", "password": PASSWORD},
        )
        assert still.status_code == 403


@pytest.mark.django_db
def test_refresh_rotation_and_reuse(rbac):
    client = Client()
    body = _register(client, "r@example.com").json()
    first = _post(client, "/api/v1/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert first.status_code == 200
    reuse = _post(client, "/api/v1/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "TOKEN_REUSE"
    second = _post(
        client, "/api/v1/auth/refresh", {"refresh_token": first.json()["refresh_token"]}
    )
    assert second.status_code == 401


@pytest.mark.django_db
def test_password_reset_simulation(rbac):
    client = Client()
    _register(client, "reset@example.com")
    raw = request_password_reset("reset@example.com")
    assert raw
    confirm = _post(
        client,
        "/api/v1/auth/password/reset/confirm",
        {"token": raw, "new_password": "NewCorrect-Horse9"},
    )
    assert confirm.status_code == 200
    old = _post(client, "/api/v1/auth/login", {"email": "reset@example.com", "password": PASSWORD})
    assert old.status_code == 401
    new = _post(
        client,
        "/api/v1/auth/login",
        {"email": "reset@example.com", "password": "NewCorrect-Horse9"},
    )
    assert new.status_code == 200


@pytest.mark.django_db
def test_password_change_revokes_refresh(rbac):
    client = Client()
    body = _register(client, "chg@example.com").json()
    token = body["access_token"]
    changed = _post(
        client,
        "/api/v1/auth/password/change",
        {"current_password": PASSWORD, "new_password": "Another-Horse9x"},
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert changed.status_code == 200
    refresh = _post(client, "/api/v1/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert refresh.status_code == 401


@pytest.mark.django_db(transaction=True)
def test_gateway_me_uses_same_jwt(rbac):
    client = Client()
    token = _register(client, "gw@example.com").json()["access_token"]
    with TestClient(gateway_app) as gw:
        denied = gw.get("/gateway/v1/me")
        assert denied.status_code == 401
        ok = gw.get("/gateway/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert ok.status_code == 200
        assert ok.json()["email"] == "gw@example.com"
        assert ok.json()["service"] == "gateway"


@pytest.mark.django_db
def test_unauthenticated_me(rbac):
    client = Client()
    response = client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"

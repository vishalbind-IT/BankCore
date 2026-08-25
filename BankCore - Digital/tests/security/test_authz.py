from __future__ import annotations

import json

import pytest
from django.test import Client

from apps.identity.constants import ROLE_EMPLOYEE
from apps.identity.models import User
from apps.identity.seed import seed_rbac
from services.auth import issue_token_pair
from services.rbac import assign_role

PASSWORD = "CorrectHorse-Battery9"


@pytest.fixture
def rbac(db):
    seed_rbac()


def _user(email: str, role: str | None = None) -> tuple[User, str]:
    from services.auth import register_user

    user = register_user(email=email, password=PASSWORD)
    if role:
        assign_role(user, role)
    tokens = issue_token_pair(user)
    return user, tokens["access_token"]


@pytest.mark.django_db
def test_idor_user_detail(rbac):
    client = Client()
    alice, alice_token = _user("alice@example.com")
    bob, _bob_token = _user("bob@example.com")
    stolen = client.get(
        f"/api/v1/users/{bob.id}",
        HTTP_AUTHORIZATION=f"Bearer {alice_token}",
    )
    assert stolen.status_code == 404
    assert stolen.json()["error"]["code"] == "NOT_FOUND"
    self_ok = client.get(
        f"/api/v1/users/{alice.id}",
        HTTP_AUTHORIZATION=f"Bearer {alice_token}",
    )
    assert self_ok.status_code == 200


@pytest.mark.django_db
def test_customer_cannot_list_staff_users(rbac):
    client = Client()
    _alice, token = _user("c@example.com")
    response = client.get("/api/v1/staff/users", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.django_db
def test_employee_can_read_other_user_not_assign_admin(rbac):
    client = Client()
    emp, emp_token = _user("emp@example.com", ROLE_EMPLOYEE)
    victim, _ = _user("victim@example.com")
    listed = client.get("/api/v1/staff/users", HTTP_AUTHORIZATION=f"Bearer {emp_token}")
    assert listed.status_code == 200
    other = client.get(
        f"/api/v1/users/{victim.id}",
        HTTP_AUTHORIZATION=f"Bearer {emp_token}",
    )
    assert other.status_code == 200
    escalate = client.post(
        f"/api/v1/staff/users/{victim.id}/roles",
        data=json.dumps({"role": "admin"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {emp_token}",
    )
    assert escalate.status_code == 403


@pytest.mark.django_db
def test_invalid_bearer_rejected(rbac):
    client = Client()
    response = client.get("/api/v1/me", HTTP_AUTHORIZATION="Bearer not-a-jwt")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_INVALID"

from __future__ import annotations

import pytest
from django.test import Client


@pytest.mark.django_db
def test_web_liveness_ok():
    client = Client()
    response = client.get("/health/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "web"
    assert body["simulation"] is True
    assert response.headers.get("X-Correlation-ID")


@pytest.mark.django_db
def test_web_readiness_sqlite_ok():
    client = Client()
    response = client.get("/health/ready/")
    assert response.status_code == 200
    body = response.json()
    assert body["checks"]["mysql"] == "ok"
    assert body["simulation"] is True


@pytest.mark.django_db
def test_api_v1_root_declares_simulation():
    client = Client()
    response = client.get("/api/v1/")
    assert response.status_code == 200
    body = response.json()
    assert body["simulation"] is True
    assert body["version"] == "v1"


@pytest.mark.django_db
def test_correlation_id_echoed():
    client = Client()
    response = client.get("/health/", HTTP_X_CORRELATION_ID="test-cid-123")
    assert response.headers.get("X-Correlation-ID") == "test-cid-123"


@pytest.mark.django_db
def test_unknown_api_route_uses_error_envelope():
    client = Client()
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert "error" in body
    assert body["error"]["code"] == "NOT_FOUND"
    assert "correlation_id" in body["error"]

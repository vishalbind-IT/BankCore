from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gateway.main import app


def test_gateway_liveness():
    with TestClient(app) as client:
        response = client.get("/gateway/v1/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["service"] == "gateway"
        assert body["simulation"] is True
        assert response.headers.get("x-correlation-id") or response.headers.get(
            "X-Correlation-ID"
        )
        assert response.headers.get("x-bankcore-simulation") == "true"


@pytest.mark.django_db
def test_gateway_readiness_django_setup():
    with TestClient(app) as client:
        response = client.get("/gateway/v1/health/ready")
        assert response.status_code == 200
        body = response.json()
        assert body["django_setup"] is True
        assert body["checks"]["mysql"] == "ok"


def test_gateway_unknown_route_envelope():
    with TestClient(app) as client:
        response = client.get("/gateway/v1/nope")
        assert response.status_code == 404
        body = response.json()
        assert body["error"]["code"] == "NOT_FOUND"


def test_gateway_openapi_under_v1():
    with TestClient(app) as client:
        spec = client.get("/gateway/v1/openapi.json")
        assert spec.status_code == 200
        body = spec.json()
        assert body["info"]["x-simulation"] is True
        assert "not NPCI" in body["info"]["description"] or "simulation" in body["info"]["description"].lower()
        paths = body["paths"]
        assert "/gateway/v1/payments" in paths
        assert "/gateway/v1/collect" in paths
        assert "/gateway/v1/qr" in paths
        assert "/gateway/v1/health" in paths
        assert "bearerAuth" in body["components"]["securitySchemes"]
        send = paths["/gateway/v1/payments"]["post"]
        params = send.get("parameters") or []
        names = {p.get("name") for p in params}
        assert "Idempotency-Key" in names
        docs = client.get("/gateway/v1/docs")
        assert docs.status_code == 200
        index = client.get("/gateway/v1")
        assert index.status_code == 200
        assert index.json()["simulation"] is True
        assert index.json()["money_writer"] == "TransactionEngine.execute"


def test_gateway_has_no_sqlalchemy_and_no_balance_writer():
    root = Path(__file__).resolve().parents[2] / "gateway"
    texts = []
    for path in root.rglob("*.py"):
        texts.append(path.read_text(encoding="utf-8").lower())
    blob = "\n".join(texts)
    assert "sqlalchemy" not in blob
    assert "account.balance" not in blob
    assert "ledgerentry.objects.create" not in blob

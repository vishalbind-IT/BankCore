from __future__ import annotations

from services.events import collection_for, redact, to_document
from services.mongo import DuplicateEvent


def test_redact_nested_secrets():
    raw = {
        "email": "a@example.com",
        "password": "secret-value",
        "nested": {"refresh_token": "abc", "ok": 1},
        "access_token": "jwt-here",
        "token_type": "Bearer",
    }
    out = redact(raw)
    assert out["email"] == "a@example.com"
    assert out["password"] == "[redacted]"
    assert out["nested"]["refresh_token"] == "[redacted]"
    assert out["nested"]["ok"] == 1
    assert out["access_token"] == "[redacted]"
    assert out["token_type"] == "Bearer"


def test_collection_routing():
    assert collection_for("LOGIN_SUCCESS") == "security_events"
    assert collection_for("ACCOUNT_FROZEN") == "security_events"
    assert collection_for("REFRESH_REUSE") == "security_events"
    assert collection_for("HTTP_REQUEST") == "api_logs"
    assert collection_for("NOTIFICATION_CREATED") == "notification_events"
    assert collection_for("FRAUD_FLAG") == "fraud_events"
    assert collection_for("TX_TRANSFER") == "activity_logs"
    assert collection_for("TX_UPI_PAY") == "activity_logs"
    assert collection_for("RECONCILIATION_COMPLETED") == "activity_logs"
    assert collection_for("USER_REGISTERED") == "activity_logs"


def test_duplicate_event_type_exists():
    assert issubclass(DuplicateEvent, Exception)

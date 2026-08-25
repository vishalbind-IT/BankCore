from __future__ import annotations

from services.tokens import decode_access, encode_access


def test_access_token_claims_are_minimal():
    token = encode_access("user-123")
    payload = decode_access(token)
    assert payload["sub"] == "user-123"
    assert payload["typ"] == "access"
    assert "jti" in payload and "iat" in payload and "exp" in payload
    assert "perms" not in payload
    assert "role" not in payload
    assert "email" not in payload

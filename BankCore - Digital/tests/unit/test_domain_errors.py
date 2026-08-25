from domain.errors import ErrorCode, error_envelope


def test_error_envelope_shape():
    body = error_envelope(
        code=ErrorCode.INSUFFICIENT_BALANCE,
        message="nope",
        details={"available": "0.00"},
        correlation_id="abc",
    )
    assert body == {
        "error": {
            "code": "INSUFFICIENT_BALANCE",
            "message": "nope",
            "details": {"available": "0.00"},
            "correlation_id": "abc",
        }
    }

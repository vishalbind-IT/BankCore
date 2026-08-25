from decimal import Decimal

from domain.risk import auth_failures, large_amount, velocity


def test_large_amount_thresholds():
    assert large_amount(Decimal("9.99"), medium=Decimal("10"), high=Decimal("25")) is None
    med = large_amount(Decimal("10.00"), medium=Decimal("10"), high=Decimal("25"))
    assert med and med.rule_id == "LARGE_AMOUNT" and med.severity == "MEDIUM"
    hi = large_amount(Decimal("25.00"), medium=Decimal("10"), high=Decimal("25"))
    assert hi and hi.severity == "HIGH"
    assert "2500" in hi.reason or "25" in hi.reason


def test_velocity_and_auth_are_explainable():
    assert velocity(4, limit=5, minutes=10) is None
    v = velocity(5, limit=5, minutes=10)
    assert v and "5" in v.reason and "10" in v.reason
    a = auth_failures(4, limit=4, minutes=15, locked=False)
    assert a and a.rule_id == "AUTH_FAILURES"
    assert "does not lock" in a.reason

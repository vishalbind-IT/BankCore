from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN

TWOPLACES = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(TWOPLACES, rounding=ROUND_HALF_EVEN)


def money_str(value) -> str:
    return f"{money(value):.2f}"

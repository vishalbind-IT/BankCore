"""12-digit account numbers: 11-digit body + Luhn check digit. Never reuse."""
from __future__ import annotations

import secrets


SYSTEM_ACCOUNT_NUMBER = "000000000001"


def luhn_check_digit(body: str) -> str:
    total = 0
    alt = False
    for ch in (body + "0")[::-1]:
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return str((10 - (total % 10)) % 10)


def generate_account_number() -> str:
    while True:
        body = f"{secrets.randbelow(10**11):011d}"
        if body == "00000000000":
            continue
        number = body + luhn_check_digit(body)
        if number != SYSTEM_ACCOUNT_NUMBER:
            return number

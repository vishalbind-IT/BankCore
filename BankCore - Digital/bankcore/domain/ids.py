"""Time-sortable public ids. TXN + 26-char Crockford ULID fits VARCHAR(32)."""
from __future__ import annotations

import secrets
import time

_ENC = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _encode(n: int, length: int) -> str:
    chars: list[str] = []
    for _ in range(length):
        chars.append(_ENC[n & 31])
        n >>= 5
    return "".join(reversed(chars))


def ulid() -> str:
    ts = int(time.time() * 1000)
    rand = int.from_bytes(secrets.token_bytes(10), "big")
    return _encode(ts, 10) + _encode(rand, 16)


def transaction_reference() -> str:
    return "TXN" + ulid()

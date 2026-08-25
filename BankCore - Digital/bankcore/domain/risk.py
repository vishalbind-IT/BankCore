"""Explainable risk findings. No Django. Never decides to block money."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Finding:
    rule_id: str
    score: int
    severity: str
    reason: str


def large_amount(amount: Decimal, *, medium: Decimal, high: Decimal) -> Finding | None:
    if amount >= high:
        return Finding(
            "LARGE_AMOUNT",
            80,
            "HIGH",
            f"Posted amount {amount} INR is at or above the high threshold {high} INR.",
        )
    if amount >= medium:
        return Finding(
            "LARGE_AMOUNT",
            55,
            "MEDIUM",
            f"Posted amount {amount} INR is at or above the medium threshold {medium} INR.",
        )
    return None


def velocity(count: int, *, limit: int, minutes: int) -> Finding | None:
    if count >= limit:
        return Finding(
            "VELOCITY",
            75,
            "HIGH",
            f"{count} posted customer-debit transactions in {minutes} minutes (threshold {limit}).",
        )
    return None


def frequent_transfers(count: int, *, limit: int, hours: int) -> Finding | None:
    if count >= limit:
        return Finding(
            "FREQUENT_TRANSFERS",
            60,
            "MEDIUM",
            f"{count} transfer/UPI posts in {hours} hours (threshold {limit}).",
        )
    return None


def failed_payments(count: int, *, limit: int, minutes: int) -> Finding | None:
    if count >= limit:
        return Finding(
            "FAILED_PAYMENTS",
            58,
            "MEDIUM",
            f"{count} FAILED collect/payment rows in {minutes} minutes (threshold {limit}).",
        )
    return None


def auth_failures(count: int, *, limit: int, minutes: int, locked: bool) -> Finding | None:
    if locked:
        return Finding(
            "AUTH_FAILURES",
            70,
            "HIGH",
            f"Account lockout is active after repeated failed logins ({count} failures in {minutes} minutes). Review only — lockout is already owned by auth.",
        )
    if count >= limit:
        return Finding(
            "AUTH_FAILURES",
            50,
            "MEDIUM",
            f"{count} failed login attempts in {minutes} minutes (threshold {limit}). Review only — this does not lock the user.",
        )
    return None


def beneficiary_churn(count: int, *, limit: int, minutes: int) -> Finding | None:
    if count >= limit:
        return Finding(
            "BENEFICIARY_CHURN",
            58,
            "MEDIUM",
            f"{count} beneficiaries added in {minutes} minutes (threshold {limit}).",
        )
    return None

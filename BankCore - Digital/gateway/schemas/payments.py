from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SendPaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: str = Field(examples=["25.00"])
    payer_vpa: str | None = Field(default=None, examples=["alice@bankcore"])
    payer_account_id: str | None = None
    payee_vpa: str | None = Field(default=None, examples=["bob@bankcore"])
    qr_payload: Any | None = None
    note: str | None = Field(default=None, max_length=140)


class CollectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: str
    requester_vpa: str | None = None
    requester_account_id: str | None = None
    payer_vpa: str | None = None
    payer_account_id: str | None = None
    note: str | None = Field(default=None, max_length=140)
    expires_in_seconds: int | None = Field(default=None, ge=30, le=24 * 3600)


class AcceptCollectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer_account_id: str | None = None
    payer_vpa: str | None = None


class RefundIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=140)


class QrIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vpa: str
    amount: str | None = None
    expires_in_seconds: int | None = Field(default=None, ge=30, le=24 * 3600)


class PaymentOut(BaseModel):
    """UPI-style payment object. Always labeled a simulation."""

    model_config = ConfigDict(extra="allow")
    id: str
    kind: str
    channel: str
    status: str
    amount: str
    currency: str = "INR"
    simulation: bool = True
    payer_vpa: str | None = None
    payee_vpa: str | None = None
    transaction_id: str | None = None
    reference: str | None = None


class PaymentListOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    results: list[PaymentOut]
    simulation: bool = True


class VpaResolveOut(BaseModel):
    """Masked payee name only — no account number (contract 10.7)."""

    model_config = ConfigDict(extra="forbid")
    vpa: str
    payee_name: str
    simulation: bool = True


class QrOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    payload: dict[str, Any]
    payload_string: str
    png_base64: str
    expires_at: str
    simulation: bool = True

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    message: str
    details: dict = Field(default_factory=dict)
    correlation_id: str | None = None


class ErrorOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error: ErrorBody


class HealthOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    service: str = "gateway"
    simulation: bool = True
    correlation_id: str | None = None


class ReadyOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    status: str
    service: str = "gateway"
    simulation: bool = True
    django_setup: bool = True
    checks: dict[str, str]
    correlation_id: str | None = None


class GatewayIndexOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    version: str
    simulation: bool = True
    docs: str
    openapi: str
    message: str
    money_writer: str
    correlation_id: str | None = None
